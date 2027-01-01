"""Unit tests for TacticalHeatmap, DangerHeatmap, and upgraded bot AI tactics."""
from dataclasses import replace
from types import SimpleNamespace
import math
import unittest
from unittest.mock import patch

import numpy as np

from solbreaker.ammunition import finish_magazine_reload, spend_round
from solbreaker.armor import ArmorHit, ShotResult
from solbreaker.arena import Arena
from solbreaker.collision import Pose
from solbreaker.training_config import TrainingConfig
from solbreaker.vehicle_data import Shell, Weapon
from solbreaker.bot_ai import BotDirector, DIFFICULTIES, TrainingBot
from solbreaker.bot_heatmap import DangerHeatmap, FlankBalance, TacticalHeatmap
from solbreaker.bot_navigation import Navigation


def _make_synthetic_map():
    """Synthetic 240x240 m map:
    - West flank (x < -40): dense city blocks (hard cover) -> heavies
    - East flank (x > +40): elevated open ridge (height +12m) -> mediums / lights
    - South-center (z ~ -50): elevated balcony overlooking center -> team 1 TDs
    - Team 1 spawns near z = -100, Team 2 spawns near z = +100.
    """
    bounds = (-120.0, -120.0, 120.0, 120.0)
    cell = 2.0
    n = 120
    heights = np.zeros((n, n), dtype=float)
    blocked = np.zeros((n, n), dtype=bool)

    xs = -120.0 + (np.arange(n) + 0.5) * cell
    zs = -120.0 + (np.arange(n) + 0.5) * cell
    xx, zz = np.meshgrid(xs, zs)

    # City blocks on west side (x in [-95, -35], z in [-40, 40])
    for bx in (-84, -64, -44):
        for bz in (-28, 0, 28):
            blocked |= (np.abs(xx - bx) <= 4.5) & (np.abs(zz - bz) <= 4.5)

    # Elevated open ridge on east flank (x in [45, 95], z in [-30, 30])
    ridge = np.exp(-(((xx - 72.0) / 22.0) ** 2 + (zz / 32.0) ** 2))
    heights += 12.0 * ridge

    # Elevated TD balcony on team 1 second line (x in [-15, 15], z in [-55, -35])
    balcony = np.exp(-((xx / 18.0) ** 2 + ((zz + 45.0) / 14.0) ** 2))
    heights += 10.0 * balcony

    nav = Navigation(bounds, heights, blocked, cell=cell)
    spawns = {
        1: ((-20.0, 0.0, -100.0), (0.0, 0.0, -100.0), (20.0, 0.0, -100.0)),
        2: ((-20.0, 0.0, 100.0), (0.0, 0.0, 100.0), (20.0, 0.0, 100.0)),
    }
    objectives = ((-64.0, 0.0), (0.0, 0.0), (72.0, 0.0))
    return nav, spawns, objectives


class BotHeatmapTests(unittest.TestCase):
    def test_tactical_heatmap_separates_heavy_cover_flank_and_td_second_line(self):
        nav, spawns, objectives = _make_synthetic_map()
        hm = TacticalHeatmap.build(nav, spawns, objectives=objectives, grid_n=32)

        bots = [
            (101, 'heavyTank', (-10.0, 0.0, -100.0)),
            (102, 'heavyTank', (0.0, 0.0, -100.0)),
            (103, 'mediumTank', (10.0, 0.0, -100.0)),
            (104, 'lightTank', (20.0, 0.0, -100.0)),
            (105, 'AT-SPG', (-5.0, 0.0, -100.0)),
        ]
        plans = hm.plan_rollout(1, bots, seed=42)
        self.assertEqual(set(plans.keys()), {101, 102, 103, 104, 105})

        # Heavies prefer west city cover (x < 0)
        self.assertLess(plans[101].opening[0], 0.0)
        # TD stays on second line (z < -10, behind the front)
        self.assertLess(plans[105].opening[2], -5.0)
        # Medium/Light take elevated/flank positions (|x| > 25)
        self.assertGreater(abs(plans[103].opening[0]), 20.0)
        self.assertGreater(abs(plans[104].opening[0]), 20.0)
        # Opening points are spaced apart so bots do not stack on one cell
        pts = [plans[e].opening for e in (101, 102, 103, 104, 105)]
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                self.assertGreaterEqual(math.hypot(pts[i][0] - pts[j][0], pts[i][2] - pts[j][2]), 18.0)

    def test_player_heatmap_blends_into_class_rollout(self):
        nav, spawns, objectives = _make_synthetic_map()
        hm = TacticalHeatmap.build(nav, spawns, objectives=objectives, grid_n=16)
        custom = np.zeros((16, 16), dtype=np.float32)
        custom[8, 13] = 10.0  # Strong player preference on far east
        hm.apply_player_heatmap({'1:heavyTank': custom.tolist()})
        self.assertGreater(float(hm.class_maps[(1, 'heavyTank')][8, 13]), 0.35)

    def test_danger_heatmap_accumulates_and_decays(self):
        dh = DangerHeatmap((-100.0, -100.0, 100.0, 100.0), grid_n=20)
        pos = (15.0, 0.0, 20.0)
        self.assertEqual(dh.heat(1, pos, 0.0), 0.0)
        dh.record_death(1, pos, 10.0)
        h1 = dh.heat(1, pos, 10.0)
        self.assertGreater(h1, 2.0)
        # After one half-life (~25s), heat drops roughly in half
        h2 = dh.heat(1, pos, 35.0)
        self.assertLess(h2, h1 * 0.6)
        self.assertGreater(h2, h1 * 0.35)
        # Other team's danger grid stays unaffected
        self.assertEqual(dh.heat(2, pos, 35.0), 0.0)

    def test_uneven_bins_never_create_a_phantom_world_origin(self):
        for shape in ((3, 5), (11, 19), (37, 43), (83, 91)):
            nz, nx = shape
            z, x = np.indices(shape)
            blocks = (x % 5 == 3) & (z % 4 != 0)
            nav = Navigation((20., 60., 20.+nx, 60.+nz), np.full(shape, 52.), blocks, cell=1.)
            spawns = {1: (nav.point(0),), 2: (nav.point(nz*nx-1),)}
            hm = TacticalHeatmap.build(nav, spawns, grid_n=16)
            self.assertLessEqual(hm.grid_n, min(shape))
            for gz, gx in np.argwhere(hm.components):
                pt = tuple(hm.best_world[gz, gx])
                node = nav.node(pt)
                self.assertIsNotNone(node)
                iz, ix = divmod(node, nx)
                self.assertTrue(nav.walkable[iz, ix])
                self.assertTrue(gz*nz//hm.grid_n <= iz < (gz+1)*nz//hm.grid_n)
                self.assertTrue(gx*nx//hm.grid_n <= ix < (gx+1)*nx//hm.grid_n)
                self.assertEqual(pt, nav.point(node))
                # Missing neighbours cannot make flat ground look like a ridge.
                self.assertAlmostEqual(hm.elevation_score[gz, gx], .5, places=4)

    def test_15v15_deterministic_connected_stages_with_slope_and_one_ray_batch(self):
        grid = np.zeros((113, 109))
        grid[:, 54:] = 20.  # The entire map is walkable, but this cliff cuts all edges.
        nav = Navigation((-109., -113., 109., 113.), grid, np.zeros_like(grid, bool))
        spawns = {1: ((-72., 0., -96.),), 2: ((-72., 0., 96.),)}
        calls = []
        def rays(starts, ends):
            calls.append((len(starts), len(ends)))
            return [(-1, None, 1.)] * len(starts)
        world = SimpleNamespace(_static_rays=rays)
        hm = TacticalHeatmap.build(nav, spawns, objectives=((56., 10.),), world=world)
        self.assertEqual(len(calls), 1)
        self.assertTrue(0 < calls[0][0] == calls[0][1] <= 384)
        bots = [(i, ('heavyTank', 'lightTank', 'mediumTank', 'AT-SPG')[i % 4],
                 (-96.+i*5, 0., -96.)) for i in range(15)]
        for team in (1, 2):
            plans = hm.plan_rollout(team, bots, seed=13)
            self.assertEqual(plans, hm.plan_rollout(team, list(reversed(bots)), seed=13))
            self.assertEqual(len(plans), 15)
            first = []
            for plan in plans.values():
                for point in plan.as_tuple():
                    self.assertLess(point[0], -1.)
                    self.assertEqual(point, nav.point(nav.nearest(point)))
                self.assertEqual(sorted(p[2] for p in plan.as_tuple()),
                                 [p[2] for p in (plan.as_tuple() if team == 1 else reversed(plan.as_tuple()))])
                self.assertTrue(all(math.dist(plan.opening[::2], p[::2]) >= 18. for p in first))
                first.append(plan.opening)
        self.assertEqual(len(calls), 1)

    def test_split_large_formation_preserves_the_outer_flanks_at_spawn(self):
        blocked = np.zeros((128, 128), bool)
        blocked[63:65, :] = True
        nav = Navigation((-128., -128., 128., 128.), np.zeros(blocked.shape), blocked)
        row = tuple((x, 0., -100.) for x in (-52., 52., -38., 38., -25., 25., -12., 12.))
        hm = TacticalHeatmap.build(nav, {1: row, 2: ((0., 0., 100.),)})
        self.assertTrue(hm.split_spawns)
        bots = [(i + 1, 'lightTank', pos) for i, pos in enumerate(row)]
        plans = hm.plan_rollout(1, bots, seed=7)
        self.assertLess(plans[1].opening[0], -50.)
        self.assertGreater(plans[2].opening[0], 50.)
        self.assertTrue(all(point[2] < 0. for plan in plans.values() for point in plan.as_tuple()))
        self.assertEqual(plans, hm.plan_rollout(1, bots[::-1], seed=7))

    def test_active_objectives_exclude_dummy_spawns_and_other_modes(self):
        nav, _, _ = _make_synthetic_map()
        def tank(eid, team, x, z):
            return SimpleNamespace(entity_id=eid, team=team, pose=Pose((x, 0., z), 0.))
        actors = {1: tank(1, 1, 0., -100.), 2: tank(2, 2, 0., 100.), 3: tank(3, 2, 999., 999.)}
        point = SimpleNamespace(position=(65., 0., 5.))
        other = SimpleNamespace(position=(-95., 0., -5.))
        arena = SimpleNamespace(vehicles=actors, training_bots={1: TrainingBot(1)}, world=None,
                                practice_slots={3}, map_spec=SimpleNamespace(map_id=6, strategic_points=(other,)))
        for capture, supremacy, expected in ((None, None, None),
                (SimpleNamespace(point=point), None, point),
                (None, SimpleNamespace(points=(other,)), other)):
            arena.base_capture, arena.supremacy = capture, supremacy
            director = BotDirector(arena)
            director.ensure_heatmaps(nav)
            director.ensure_heatmaps(nav)
            hm = director.tactical_heatmap
            self.assertEqual(hm.spawns[2], actors[2].pose.position)
            self.assertEqual(director.stats['heatmap_rollouts'], 1)
            if expected is None:
                self.assertFalse(hm.objective_score.any())
            else:
                index = np.unravel_index(hm.objective_score.argmax(), hm.objective_score.shape)
                self.assertLess(math.dist(hm.best_world[index][::2], expected.position[::2]), 7.)
        arena.football_rules = object()
        director = BotDirector(arena)
        director.ensure_heatmaps(nav)
        self.assertIsNone(director.tactical_heatmap)
        self.assertIsNone(director.danger_heatmap)

    def test_invalid_player_data_and_no_paths_keep_safe_fallback(self):
        nav, spawns, _ = _make_synthetic_map()
        hm = TacticalHeatmap.build(nav, spawns)
        before = hm.class_maps[1, 'lightTank'].copy()
        hm.apply_player_heatmap(['not a mapping'])
        np.testing.assert_array_equal(before, hm.class_maps[1, 'lightTank'])
        for bad in ([[1.], [2., 3.]], [['no']], [[-2.]], [[float('inf')]], [[float('nan')]]):
            hm.apply_player_heatmap({'1:lightTank': bad})
            np.testing.assert_array_equal(before, hm.class_maps[1, 'lightTank'])
        nav = Navigation((0., 0., 6., 6.), np.zeros((3, 3)), np.ones((3, 3), bool))
        hm = TacticalHeatmap.build(nav, spawns)
        self.assertEqual(hm.plan_rollout(1, [(1, 'heavyTank', (1., 0., 1.))]), {})

    def test_unicum_difficulty_profile_exists_and_is_sharpest(self):
        self.assertIn('unicum', DIFFICULTIES)
        self.assertLess(DIFFICULTIES['unicum'].reaction_seconds, DIFFICULTIES['hard'].reaction_seconds)
        self.assertGreater(DIFFICULTIES['unicum'].lead_factor, DIFFICULTIES['hard'].lead_factor)
        ai = TrainingBot(7, 'unicum', vehicle_class='mediumTank')
        self.assertEqual(ai.difficulty, 'unicum')

    def test_observe_bounce_and_blind_hit_reaction(self):
        bot = SimpleNamespace(
            entity_id=1, team=1, alive=True,
            pose=SimpleNamespace(position=(0.0, 0.0, 0.0), yaw=0.0),
        )
        enemy = SimpleNamespace(
            entity_id=2, team=2, alive=True,
            pose=SimpleNamespace(position=(60.0, 0.0, 0.0), yaw=0.0),
        )
        ai = TrainingBot(1, 'hard', vehicle_class='heavyTank')
        arena = SimpleNamespace(
            vehicles={1: bot, 2: enemy},
            training_bots={1: ai},
            world=None,
            sense_match=None,
        )
        director = BotDirector(arena)
        director.danger_heatmap = DangerHeatmap((-100.0, -100.0, 100.0, 100.0))

        # Bounce tracking
        director.observe_bounce(bot, enemy, 12.0)
        self.assertEqual(ai.bounces_on_target[2][0], 1)

        # Unspotted incoming hit sets blind_threat and records danger
        director.observe_incoming_hit(bot, enemy, 15.0, (-1., 0., 0.))
        self.assertIsNotNone(ai.blind_threat)
        self.assertGreater(director.danger_heatmap.heat(1, ai.blind_threat[0], 15.0), 1.0)
        self.assertEqual(director.danger_heatmap.heat(1, enemy.pose.position, 15.0), 0.0)


class BotAmmunitionTests(unittest.TestCase):
    def setUp(self):
        terrain = SimpleNamespace(height=lambda x, z: 0.)
        self.arena = Arena([dict(id=1, nickname='Player')], b'', terrain, now=1.,
                           training=TrainingConfig(mode='bots', difficulty='hard'))
        self.addCleanup(self.arena.close)
        self.ai = self.arena.training_bot
        self.bot = self.arena.vehicles[self.ai.entity_id]
        self.enemy = self.arena.vehicle_for(1)
        self.enemy.pose = Pose((0., 0., 50.), 0.)
        self.bot.pose = Pose((0., 0., 0.), 0.)
        self.ap = Shell(1, 100., 300., (180., 170.), 0., 1., 750., 0., 700.)
        self.gold = replace(self.ap, compact_id=2, kind='ARMOR_PIERCING_CR', penetration=(240., 165.))
        self.he = replace(self.ap, compact_id=3, kind='HIGH_EXPLOSIVE', damage=450., penetration=(50., 50.))
        self.equip()

    def equip(self, clip=1, shells=None, loadout=None, **options):
        self.bot.definition = SimpleNamespace(weapon=Weapon(40, clip, 2., 10.,
                                                shells or (self.ap, self.gold, self.he), **options))
        self.bot.loadout_shells = loadout
        self.arena._configure_ammunition(self.bot)

    def choose(self, now=10.):
        self.arena._training_bot_choose_shell(self.bot, self.enemy, self.ai, now)
        return self.bot.next_shell

    def test_mixed_reserve_only_for_unconfigured_ground_npc(self):
        self.assertEqual(self.bot.ammo_by_shell, {1: 26, 2: 8, 3: 6})
        self.assertEqual(sum(self.bot.ammo_by_shell.values()), 40)
        self.enemy.definition = self.bot.definition
        self.arena._configure_ammunition(self.enemy)
        self.assertEqual(self.enemy.ammo_by_shell, {1: 40, 2: 0, 3: 0})
        self.equip(loadout=(1, 5, 2, 1, 3, 0))
        self.assertEqual(self.bot.ammo_by_shell, {1: 5, 2: 1, 3: 0})
        self.equip(clip=39)
        self.assertGreaterEqual(self.bot.ammo, 39)
        self.assertEqual(sum(self.bot.ammo_by_shell.values()), 40)

    def test_bounce_uses_real_shell_power_and_expires_or_resets(self):
        self.ai.set_difficulty('normal')
        director = self.arena.bot_director
        director.observe_bounce(self.bot, self.enemy, 5.)
        self.assertEqual(self.choose(), 0)
        director.observe_bounce(self.bot, self.enemy, 8.)
        self.assertEqual(self.choose(), 2)
        self.enemy.pose = Pose((0., 0., 500.), 0.)
        self.assertEqual(self.choose(), 0)
        self.enemy.pose = Pose((0., 0., 50.), 0.)
        self.assertEqual(self.choose(39.), 0)
        director.observe_death(self.enemy, 40.)
        self.assertFalse(self.ai.bounces_on_target)

    def test_shields_and_invulnerability_are_not_bad_armour_matchups(self):
        event = SimpleNamespace(shot=1, shooter=self.bot.entity_id, target=self.enemy.entity_id,
                                point=(0., 0., 50.), direction=(0., 0., 1.), at=5., target_state=None)
        hit = SimpleNamespace(external=False)

        def impact(outcome, damage):
            self.arena._apply_impact(event, ShotResult(outcome, hit, damage), self.enemy.entity_id,
                                     direct=True, shell=self.ap)

        with patch.object(self.arena, '_consume_boss_shield', return_value=True):
            impact('penetrated', 100)
        self.assertFalse(self.ai.bounces_on_target)
        self.enemy.sandbox_god_mode = True
        impact('not_penetrated', 0)
        self.assertFalse(self.ai.bounces_on_target)
        self.enemy.sandbox_god_mode = False
        impact('ricochet', 0)
        self.assertEqual(self.choose(), 2)
        impact('penetrated', 10)
        self.assertFalse(self.ai.bounces_on_target)
        self.assertEqual(self.choose(), 0)

    def test_ordinary_heat_is_available_but_he_must_reach_the_enemy(self):
        heat = replace(self.gold, kind='HOLLOW_CHARGE')
        self.equip(shells=(self.ap, heat, replace(self.he, max_distance=40.)))
        self.enemy.health = 1
        self.arena.bot_director.observe_bounce(self.bot, self.enemy, 5.)
        self.assertEqual(self.choose(), 2)
        self.ai.set_difficulty('easy')
        self.assertEqual(self.choose(), 0)

    def test_revalidate_target_and_stock_at_the_actual_reload_boundary(self):
        bot = self.bot
        self.ai.target_id = self.enemy.entity_id
        self.ai.visible.add(self.ai.target_id)
        spend_round(bot, False)
        bot.reload_at = 15.
        self.arena.bot_director.observe_bounce(bot, self.enemy, 13.)
        self.arena._training_bot_reload(bot, self.ai, 14.)
        self.assertEqual((bot.shell_id, bot.next_shell, bot.clip, bot.reload_at), (1, 2, 0, 15.))
        other = SimpleNamespace(entity_id=999, team=self.enemy.team, alive=True,
                                health=400, pose=self.enemy.pose)
        self.arena.vehicles[999] = other
        self.ai.target_id, self.ai.visible = 999, {999}
        self.arena._training_bot_reload(bot, self.ai, 15.)
        self.assertEqual(bot.next_shell, 0)
        self.assertEqual(finish_magazine_reload(bot), 0)
        self.assertEqual((bot.shell_id, bot.clip, bot.ammo), (1, 1, 25))
        bot.next_shell = 2
        bot.ammo_by_shell[2] = bot.ammo_by_shell[3] = 0
        self.assertEqual(self.choose(16.), 0)
        del self.arena.vehicles[999]

    def test_partial_drum_keeps_its_rounds_and_returns_to_ap(self):
        self.equip(clip=4, loadout=(1, 10, 2, 2, 3, 1))
        self.enemy.health = 189
        bot = self.bot
        bot.clip = 2
        self.assertEqual(self.choose(), 0)
        spend_round(bot, False)
        self.assertEqual(finish_magazine_reload(bot), 0)
        self.assertEqual(self.choose(), 3)
        self.assertEqual((bot.shell_id, bot.clip), (1, 1))
        spend_round(bot, False)
        self.assertEqual(finish_magazine_reload(bot), 3)
        self.assertEqual((bot.clip, bot.ammo), (1, 1))
        self.enemy.health = 190
        self.assertEqual(self.choose(), 1)
        spend_round(bot, False)
        self.assertEqual(finish_magazine_reload(bot), 1)
        self.assertEqual((bot.clip, bot.ammo), (4, 8))

    def test_special_rounds_bursts_pumps_and_autocannons(self):
        for special in (replace(self.gold, railgun=True), replace(self.gold, healing_level=1),
                        replace(self.gold, poison_level=1), replace(self.gold, missile=SimpleNamespace(max_speed=800.))):
            self.equip(shells=(self.ap, special, self.he), loadout=(1, 10, 2, 10, 3, 1))
            self.arena.bot_director.observe_bounce(self.bot, self.enemy, 9.)
            self.assertEqual(self.choose(), 0)
            self.bot.next_shell = 2
            self.enemy.health = 1
            self.assertEqual(self.choose(), 2)
            self.enemy.health = 280
        self.enemy.health = 1
        self.equip(clip=4, heat_per_round=.1)
        self.assertEqual(self.choose(), 0)
        self.equip(clip=4, burst_count=2, burst_interval=.15)
        self.bot.clip, self.bot.burst_remaining = 1, 1
        self.assertEqual(self.choose(), 0)
        self.equip(clip=3, pump_reload_times=(5., 4., 3.))
        self.bot.clip, self.bot.pump_at = 2, 15.
        self.assertEqual(self.choose(), 0)
        self.assertEqual(self.bot.pump_at, 15.)


class BotPersonalityAndReloadPunishTests(unittest.TestCase):
    def test_same_class_teammates_get_deterministic_distinct_personalities(self):
        # Test both consecutive IDs and step-3 IDs (same-class roster slots).
        heavies = [TrainingBot(entity_id=201 + i * 3, vehicle_class='heavyTank') for i in range(6)]
        names = [b.personality.name for b in heavies]
        self.assertEqual(len(set(names)), 3)
        # Re-creating with the same entity_id produces the exact same archetype.
        again = [TrainingBot(entity_id=201 + i * 3, vehicle_class='heavyTank').personality.name for i in range(6)]
        self.assertEqual(names, again)

    def test_enemy_reload_tracking_and_cover_punish(self):
        nav, _, _ = _make_synthetic_map()
        ai = TrainingBot(101, difficulty='hard', vehicle_class='heavyTank')
        arena = SimpleNamespace(
            vehicles={},
            training_bots={},
            world=None,
            terrain=None,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(),
            base_points=(),
            domination_points=(),
            _training_bot_braking_acceleration=lambda v: 10.0,
        )
        director = BotDirector(arena)
        director.navigation = nav
        enemy = SimpleNamespace(
            entity_id=201,
            team=2,
            alive=True,
            pose=Pose((0., 0., 25.), 0.),
            definition=SimpleNamespace(weapon=SimpleNamespace(reload=12.0)),
            clip_size=1,
            gun=SimpleNamespace(reload=12.0, clip=1, yaw_limits=(-math.pi, math.pi)),
            speed=0.,
            health=1000,
            max_health=1000,
        )
        bot = SimpleNamespace(
            entity_id=101,
            team=1,
            alive=True,
            pose=Pose((0., 0., 0.), 0.),
            gun=SimpleNamespace(reload=8.0, clip=1, yaw_limits=(-math.pi, math.pi)),
            reload_at=14.0,
            clip=0,
            speed=0.,
            health=1000,
            max_health=1000,
        )
        arena.vehicles = {101: bot, 201: enemy}
        arena.training_bots = {101: ai}
        ai.target_id = 201
        ai.visible = {201}
        ai.known = {201: (enemy.pose.position, 10.0)}

        # Enemy fires a 12s gun at t=10.0 -> estimated reload window = 10.2s (until 20.2s).
        director.observe_shot(enemy, 10.0)
        self.assertAlmostEqual(director.enemy_reloading(1, 201, 10.0), 10.2, places=3)
        self.assertEqual(director.enemy_reloading(2, 201, 10.0), 0.0)

        # Bot has 4.0s left on reload, enemy has 10.2s -> punish skips retreating to cover.
        ai.next_cover_check = 0.0
        self.assertIsNone(director._cover(bot, ai, enemy.pose.position, 10.0))
        self.assertEqual(director.stats['reload_punishes'], 1)

        # Enemy death clears the tracked reload window.
        director.observe_death(enemy, 12.0)
        self.assertEqual(director.enemy_reloading(1, 201, 12.0), 0.0)

    def test_weakspot_aim_picks_lower_effective_armor_and_caches(self):
        nav, _, _ = _make_synthetic_map()
        calls = []

        class FakeArmor:
            def intersections(self, origin, direction, pose, **kwargs):
                calls.append(direction)
                # Lower ray (pointing below mid hull y < 0.85) hits a thin 80mm LGP;
                # upper hull / turret hits a 260mm plate.
                target_y = origin[1] + direction[1] * 30.0
                thick = 80.0 if target_y < 0.85 else 260.0
                return [ArmorHit(30.0, (0., target_y, 30.), (0., 0., -1.), 'hull', 1, thick, 1.0, False)]

        world = SimpleNamespace(
            assets_for=lambda eid: SimpleNamespace(armor=FakeArmor()),
            _component_bounds=lambda eid: [('hull', (-1.5, 0.2, -2.5), (1.5, 1.8, 2.5))],
        )
        arena = SimpleNamespace(
            vehicles={},
            training_bots={},
            world=world,
            terrain=None,
            recon=None,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(),
            base_points=(),
            domination_points=(),
            shell_for=lambda v: SimpleNamespace(penetration=(180.0, 160.0), power=lambda d: 180.0),
        )
        director = BotDirector(arena)
        director.navigation = nav
        enemy = SimpleNamespace(
            entity_id=201, team=2, alive=True,
            pose=Pose((0., 0., 30.), 0.),
            gun=SimpleNamespace(yaw=0., pitch=0.),
        )
        bot = SimpleNamespace(
            entity_id=101, team=1, alive=True,
            pose=Pose((0., 0., 0.), 0.),
            gun=SimpleNamespace(TURRET=(0., 1.2, 0.), GUN=(0., .3, 0.)),
        )
        arena.vehicles = {101: bot, 201: enemy}
        ai = TrainingBot(101, difficulty='unicum', vehicle_class='heavyTank')
        ai.visible = {201}
        ai.known = {201: (enemy.pose.position, 5.0)}

        aim = director._aim_origin(bot, ai, 201, 5.0)
        self.assertLess(aim[1], enemy.pose.position[1])
        self.assertEqual(director.stats['weakspot_aims'], 1)
        count_after_first = len(calls)
        # Cached within 0.55s: zero extra ArmorModel raycasts.
        aim2 = director._aim_origin(bot, ai, 201, 5.2)
        self.assertEqual(aim2, aim)
        self.assertEqual(len(calls), count_after_first)

    def test_hull_down_holds_ridge_when_loaded_and_reverses_on_reload(self):
        nav, _, _ = _make_synthetic_map()
        # Synthetic ridge crest at z = 5m (+0.9m above z = 0m), sloping down toward target at z = 60m.
        terrain = SimpleNamespace(
            height=lambda x, z: 0.9 * math.exp(-((z - 5.0) / 5.5) ** 2)
        )
        arena = SimpleNamespace(
            vehicles={},
            training_bots={},
            world=None,
            terrain=terrain,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(),
            base_points=(),
            domination_points=(),
            _training_bot_braking_acceleration=lambda v: 10.0,
        )
        director = BotDirector(arena)
        director.navigation = nav
        bot = SimpleNamespace(
            entity_id=101, team=1, alive=True,
            pose=Pose((0., terrain.height(0., 0.), 0.), 0.),
            gun=SimpleNamespace(
                yaw=0., yaw_limits=(-math.pi, math.pi),
                pitch_limits=lambda y: (-0.175, 0.35),
                TURRET=(0., 1.3, 0.), GUN=(0., .3, 0.),
            ),
            reload_at=0.0,
            clip=1,
            speed=0.0,
        )
        ai = TrainingBot(101, difficulty='hard', vehicle_class='mediumTank')
        arena.vehicles[101] = bot
        arena.training_bots[101] = ai
        threat = (0., 0., 60.)

        # Loaded on the ridge -> hold position (0 flags).
        flags = director._drive_hull_down(bot, ai, threat, 10.0, 10.0)
        self.assertEqual(flags, 0)
        self.assertGreaterEqual(director.stats['hull_down_holds'], 1)

        # On long reload -> reverse behind the crest.
        bot.reload_at = 16.0
        bot.clip = 0
        flags_reload = director._drive_hull_down(bot, ai, threat, 10.0, 10.0)
        self.assertTrue(bool(flags_reload & ai.REVERSE))

    def test_flank_balance_reinforces_losing_flank_and_detects_outnumbered(self):
        spawns = {1: (0., 0., -100.), 2: (0., 0., 100.)}
        fb = FlankBalance(spawns, map_span=240.0)
        # Bot 101 is on clear right flank (x = +80); ally 102 is losing left flank (x = -80) vs 2 enemies.
        b101 = SimpleNamespace(entity_id=101, team=1, alive=True, health=1500, pose=Pose((80., 0., 0.), 0.))
        b102 = SimpleNamespace(entity_id=102, team=1, alive=True, health=900, pose=Pose((-80., 0., 0.), 0.))
        e201 = SimpleNamespace(entity_id=201, team=2, alive=True, health=1400, pose=Pose((-82., 0., 10.), 0.))
        e202 = SimpleNamespace(entity_id=202, team=2, alive=True, health=1300, pose=Pose((-78., 0., 15.), 0.))
        ai101 = TrainingBot(101, difficulty='hard', vehicle_class='mediumTank')
        ai102 = TrainingBot(102, difficulty='hard', vehicle_class='heavyTank')
        ai102.known = {201: (e201.pose.position, 20.0), 202: (e202.pose.position, 20.0)}
        arena = SimpleNamespace(
            vehicles={101: b101, 102: b102, 201: e201, 202: e202},
            training_bots={101: ai101, 102: ai102},
        )
        goal = fb.reinforce_goal(arena, b101, ai101, 22.0)
        self.assertEqual(goal, (-80., 0., 0.))
        self.assertTrue(fb.outnumbered(arena, 1, b102.pose.position, 22.0))
        self.assertFalse(fb.outnumbered(arena, 1, b101.pose.position, 22.0))

    def test_team_minimap_relay_shares_spotted_enemy_without_granting_visibility(self):
        nav, _, _ = _make_synthetic_map()
        b101 = SimpleNamespace(entity_id=101, team=1, alive=True, account_id=None, pose=Pose((-60., 0., 0.), 0.))
        b102 = SimpleNamespace(entity_id=102, team=1, alive=True, account_id=None, pose=Pose((60., 0., 0.), 0.))
        e201 = SimpleNamespace(entity_id=201, team=2, alive=True, account_id=None, pose=Pose((-60., 0., 30.), 0.))
        ai101 = TrainingBot(101, difficulty='hard', vehicle_class='lightTank')
        ai102 = TrainingBot(102, difficulty='hard', vehicle_class='mediumTank')
        # Only b101 has direct line of sight; b102 is blocked by a wall.
        world = SimpleNamespace(
            _static_rays=lambda starts, ends: [
                (-1, None, 1.0) if s[0] < 0 else (1, None, 0.4) for s in starts
            ]
        )
        arena = SimpleNamespace(
            vehicles={101: b101, 102: b102, 201: e201},
            training_bots={101: ai101, 102: ai102},
            world=world,
            terrain=None,
            recon=None,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(),
            base_points=(),
            domination_points=(),
        )
        director = BotDirector(arena)
        director.navigation = nav
        director._perceive([101, 102], 15.0)
        self.assertIn(201, ai101.visible)
        self.assertNotIn(201, ai102.visible)
        self.assertIn(201, ai102.known)
        self.assertGreaterEqual(director.stats['radio_relays'], 1)

    def test_tactical_retreat_reverses_when_outnumbered_1v3(self):
        nav, _, _ = _make_synthetic_map()
        bot = SimpleNamespace(
            entity_id=101, team=1, alive=True, speed=2., reload_at=0., clip=1,
            health=1500, max_health=2000, pose=Pose((0., 0., 0.), 0.),
        )
        enemies = {
            201: SimpleNamespace(entity_id=201, team=2, alive=True, pose=Pose((-6., 0., 30.), 0.)),
            202: SimpleNamespace(entity_id=202, team=2, alive=True, pose=Pose((0., 0., 32.), 0.)),
            203: SimpleNamespace(entity_id=203, team=2, alive=True, pose=Pose((6., 0., 30.), 0.)),
        }
        ai = TrainingBot(101, difficulty='unicum', vehicle_class='heavyTank')
        ai.visible = {201, 202, 203}
        arena = SimpleNamespace(
            vehicles={101: bot, **enemies},
            training_bots={101: ai},
            world=None, terrain=None, recon=None,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(), base_points=(), domination_points=(),
            _training_bot_braking_acceleration=lambda v: 10.0,
        )
        director = BotDirector(arena)
        director.navigation = nav
        flags = director._drive_retreat(bot, ai, (0., 0., 32.), 20.0, 10.0)
        self.assertIsNotNone(flags)
        self.assertTrue(bool(flags & ai.REVERSE))
        self.assertEqual(director.stats['tactical_retreats'], 1)

    def test_anti_stall_nudges_motionless_bot_after_11s(self):
        nav, _, _ = _make_synthetic_map()
        bot = SimpleNamespace(
            entity_id=101, team=1, alive=True, speed=0., pose=Pose((0., 0., 0.), 0.),
        )
        ai = TrainingBot(101, difficulty='hard', vehicle_class='AT-SPG')
        arena = SimpleNamespace(
            vehicles={101: bot}, training_bots={101: ai},
            world=None, terrain=None, recon=None,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(), base_points=(), domination_points=(),
            _training_bot_braking_acceleration=lambda v: 10.0,
        )
        director = BotDirector(arena)
        director.navigation = nav
        self.assertIsNone(director._check_anti_stall(bot, ai, (0., 0., 40.), False, 10.0))
        flags = director._check_anti_stall(bot, ai, (0., 0., 40.), False, 22.0)
        self.assertIsNotNone(flags)
        self.assertTrue(bool(flags & ai.REVERSE))
        self.assertEqual(director.stats['anti_stalls'], 1)

    def test_enemy_looking_away_skips_cover_and_travel_preaims_known_threat(self):
        nav, _, _ = _make_synthetic_map()
        bot = SimpleNamespace(
            entity_id=101, team=1, alive=True, speed=0., flags=0,
            reload_at=15.0, clip=0, pose=Pose((0., 0., 0.), 0.),
            gun=SimpleNamespace(
                yaw=0., yaw_limits=(-math.pi, math.pi),
                TURRET=(0., 1.2, 0.), GUN=(0., .3, 0.),
                set_point=lambda pt, local: None,
            ),
        )
        # Enemy at z=30 facing +X (pi/2) with turret at 0 -> barrel is 90 deg away from bot.
        enemy = SimpleNamespace(
            entity_id=201, team=2, alive=True,
            pose=Pose((0., 0., 30.), math.pi / 2),
            gun=SimpleNamespace(yaw=0.),
        )
        ai = TrainingBot(101, difficulty='unicum', vehicle_class='mediumTank')
        ai.target_id = 201
        ai.visible = {201}
        ai.known = {201: (enemy.pose.position, 10.0)}
        arena = SimpleNamespace(
            vehicles={101: bot, 201: enemy}, training_bots={101: ai},
            world=None, terrain=None, recon=None,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(), base_points=(), domination_points=(),
        )
        director = BotDirector(arena)
        director.navigation = nav
        ai.next_cover_check = 0.0
        director._cover(bot, ai, enemy.pose.position, 10.0)
        self.assertIsNone(ai.cover_goal)
        self.assertEqual(director.stats['flank_punishes'], 1)

        # Without an active target, _travel_aim pre-aims toward a recent known contact on the right.
        ai.target_id = None
        ai.known = {201: ((20., 0., 20.), 10.0)}
        director._travel_aim(bot, ai, 12.0)
        self.assertGreater(ai.travel_look, 0.0)

    def test_crossfire_rewards_flank_angle_and_fan_scan_180_caches(self):
        nav, _, _ = _make_synthetic_map()
        calls = []
        world = SimpleNamespace(
            _static_rays=lambda starts, ends: (
                calls.append(len(starts))
                or [(-1, None, 1.0) if e[0] > 0 else (1, None, 0.25) for e in ends]
            )
        )
        bot = SimpleNamespace(entity_id=101, team=1, alive=True, pose=Pose((0., 0., 0.), 0.))
        ally = SimpleNamespace(entity_id=102, team=1, alive=True, pose=Pose((0., 0., 10.), 0.))
        enemy = SimpleNamespace(entity_id=201, team=2, alive=True, pose=Pose((0., 0., 40.), 0.))
        ai101 = TrainingBot(101, difficulty='unicum', vehicle_class='mediumTank')
        ai102 = TrainingBot(102, difficulty='unicum', vehicle_class='heavyTank')
        ai102.target_id = 201
        arena = SimpleNamespace(
            vehicles={101: bot, 102: ally, 201: enemy},
            training_bots={101: ai101, 102: ai102},
            world=world, terrain=None, recon=None,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(), base_points=(), domination_points=(),
        )
        director = BotDirector(arena)
        director.navigation = nav

        # Crossfire: 90 deg from ally's firing line gets negative penalty (bonus), 0 deg gets positive penalty.
        self.assertLess(director._crossfire_penalty(bot, 201, (30., 0., 40.)), 0.0)
        self.assertGreater(director._crossfire_penalty(bot, 201, (0., 0., 15.)), 0.0)

        # 180-degree fan scan casts 5 rays and caches for 0.55s.
        fan1 = director._fan_scan_180(bot, ai101, 10.0)
        self.assertEqual(len(fan1), 5)
        self.assertEqual(calls, [5])
        fan2 = director._fan_scan_180(bot, ai101, 10.2)
        self.assertEqual(fan2, fan1)
        self.assertEqual(calls, [5])

        # Visible incoming hit marks attacker_id for immediate focus switch.
        ai101.visible = {201}
        director.observe_incoming_hit(bot, enemy, 10.5, (0., 0., -1.))
        self.assertEqual(ai101.attacker_id, 201)
        self.assertGreater(ai101.attacker_until, 10.5)

    def test_retreat_triggers_under_focus_even_with_nearby_ally(self):
        nav, _, _ = _make_synthetic_map()
        bot = SimpleNamespace(
            entity_id=101, team=1, alive=True, speed=0., reload_at=0., clip=1,
            health=1200, max_health=2000, pose=Pose((0., 0., 0.), 0.),
        )
        ally = SimpleNamespace(entity_id=102, team=1, alive=True, pose=Pose((35., 0., 0.), 0.))
        e1 = SimpleNamespace(entity_id=201, team=2, alive=True, pose=Pose((-5., 0., 40.), 0.))
        e2 = SimpleNamespace(entity_id=202, team=2, alive=True, pose=Pose((5., 0., 40.), 0.))
        ai = TrainingBot(101, difficulty='unicum', vehicle_class='mediumTank')
        ai.visible = {201, 202}
        ai.last_hit_at = 19.0
        arena = SimpleNamespace(
            vehicles={101: bot, 102: ally, 201: e1, 202: e2},
            training_bots={101: ai},
            world=None, terrain=None, recon=None,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(), base_points=(), domination_points=(),
            _training_bot_braking_acceleration=lambda v: 10.0,
        )
        director = BotDirector(arena)
        director.navigation = nav
        flags = director._drive_retreat(bot, ai, (0., 0., 40.), 20.0, 10.0)
        self.assertIsNotNone(flags)
        self.assertTrue(bool(flags & ai.REVERSE))

    def test_steering_hysteresis_and_voice_push_roles(self):
        ai = TrainingBot(101, difficulty='unicum', vehicle_class='mediumTank')
        # Error 0.25 rad engages RIGHT; at 0.12 rad (< TURN_DEADZONE 0.18, > 0.08) it keeps turning smoothly.
        f1 = ai.controls(Pose((0., 0., 0.), 0.), (math.sin(0.25) * 60., 0., math.cos(0.25) * 60.), 1.0, closing_speed=5.)
        self.assertTrue(bool(f1 & ai.RIGHT) and bool(f1 & ai.FORWARD))
        f2 = ai.controls(Pose((0., 0., 0.), 0.), (math.sin(0.12) * 60., 0., math.cos(0.12) * 60.), 1.1, closing_speed=5.)
        self.assertTrue(bool(f2 & ai.RIGHT) and bool(f2 & ai.FORWARD))
        f3 = ai.controls(Pose((0., 0., 0.), 0.), (math.sin(0.04) * 60., 0., math.cos(0.04) * 60.), 1.2, closing_speed=5.)
        self.assertEqual(f3, ai.FORWARD)

        # Voice-chat push: 4 alive allies vs 2 enemies -> healthy tank is vanguard, low-HP ally is backline.
        nav, _, _ = _make_synthetic_map()
        healthy = SimpleNamespace(entity_id=101, team=1, alive=True, health=1800, max_health=2000, reload_at=0., pose=Pose((0., 0., 0.), 0.))
        low_hp = SimpleNamespace(entity_id=102, team=1, alive=True, health=300, max_health=2000, reload_at=0., pose=Pose((10., 0., 0.), 0.))
        a3 = SimpleNamespace(entity_id=103, team=1, alive=True, health=1500, max_health=2000, reload_at=0., pose=Pose((20., 0., 0.), 0.))
        a4 = SimpleNamespace(entity_id=104, team=1, alive=True, health=1500, max_health=2000, reload_at=0., pose=Pose((30., 0., 0.), 0.))
        e1 = SimpleNamespace(entity_id=201, team=2, alive=True, health=1000, max_health=2000, pose=Pose((0., 0., 50.), 0.))
        e2 = SimpleNamespace(entity_id=202, team=2, alive=True, health=1000, max_health=2000, pose=Pose((10., 0., 50.), 0.))
        ai2 = TrainingBot(102, difficulty='unicum', vehicle_class='mediumTank')
        arena = SimpleNamespace(
            vehicles={101: healthy, 102: low_hp, 103: a3, 104: a4, 201: e1, 202: e2},
            training_bots={101: ai, 102: ai2},
            world=None, terrain=None, recon=None,
            rules=SimpleNamespace(map_name='test'),
            training=TrainingConfig(), base_points=(), domination_points=(),
        )
        director = BotDirector(arena)
        director.navigation = nav
        self.assertEqual(director._voice_push_role(healthy, ai, 10.0), 'vanguard')
        self.assertEqual(director._voice_push_role(low_hp, ai2, 10.0), 'backline')

    def test_bot_aircraft_frame_launches_a10_jet_and_ka50_helicopter(self):
        arena = Arena.__new__(Arena)
        arena.started = True
        arena.finished_at = 0.0
        arena.step_count = 120
        arena._aircraft_flights = {}
        arena.engines = {}
        arena.terrain = SimpleNamespace(height=lambda x, z: 0.0)
        set_calls = []

        def set_vel(eid, vel, spin, sandbox_landing=False):
            set_calls.append((eid, vel))
            return True

        arena.world = SimpleNamespace(
            supports_flight=True,
            GRAVITY=9.81,
            airspace_entities=set(),
            assets=SimpleNamespace(bounds=(-250., -250., 250., 250.)),
            motion={
                201: SimpleNamespace(velocity=(0., 0., 0.), grounded=True),
                202: SimpleNamespace(velocity=(0., 0., 0.), grounded=True),
            },
            flight_height=lambda x, z: 0.0,
            flight_spin=lambda e: (0., 0., 0.),
            movement_bounds=lambda e: (-250., -250., 250., 250.),
            set_flight_velocity=set_vel,
        )
        a10 = SimpleNamespace(
            entity_id=201, account_id=None, team=1, alive=True,
            pose=Pose((0., 1.0, 0.), 0.),
            definition=SimpleNamespace(flight_kind='jet'),
            engine_mode=(0, 0),
        )
        ka50 = SimpleNamespace(
            entity_id=202, account_id=None, team=1, alive=True,
            pose=Pose((20., 1.0, 0.), 0.),
            definition=SimpleNamespace(flight_kind='helicopter'),
            engine_mode=(0, 0),
        )
        ai_a10 = TrainingBot(201, difficulty='unicum', vehicle_class='lightTank')
        ai_ka50 = TrainingBot(202, difficulty='unicum', vehicle_class='lightTank')
        arena.vehicles = {201: a10, 202: ka50}
        arena.training_bots = {201: ai_a10, 202: ai_ka50}
        arena._step_flares = lambda *args, **kwargs: None

        flying, piloted = set(), set()
        arena._bot_aircraft_frame(10.0, 1 / 60, flying, piloted)
        self.assertIn(201, arena._aircraft_flights)
        self.assertIn(202, arena._aircraft_flights)
        self.assertIn(201, flying)
        self.assertIn(202, flying)
        self.assertIn(201, arena.world.airspace_entities)
        # Second frame exercises active jet orbit & helicopter climb without errors.
        a10.pose = Pose((0., 45.0, 30.), 0.)
        ka50.pose = Pose((20., 12.0, 0.), 0.)
        arena.world.motion[201].velocity = (0., 5., 35.)
        arena.world.motion[202].velocity = (0., 3., 0.)
        flying2, piloted2 = set(), set()
        arena._bot_aircraft_frame(10.5, 1 / 60, flying2, piloted2)
        self.assertEqual(flying2, {201, 202})

    def test_pitch_limit_reposition_and_slope_scoring(self):
        # Sand dune crest at z = 6: uphill for z < 6 (bad for T-72 depression), downhill for z > 6.
        terrain = SimpleNamespace(height=lambda x, z: max(0.0, 2.2 - 0.16 * abs(z - 6.0)))
        arena = SimpleNamespace(
            vehicles={}, training_bots={}, team_spotting=False,
            world=None, terrain=terrain,
            battle_rules=None,
            domination_points=(),
            _training_bot_braking_acceleration=lambda v: 10.0,
        )
        director = BotDirector(arena)
        bot = SimpleNamespace(
            entity_id=301, team=1, alive=True,
            pose=Pose((0., terrain.height(0., 0.), 0.), 0.),
            gun=SimpleNamespace(
                yaw=0., yaw_limits=(-math.pi, math.pi),
                # T-72 style: -5.7 deg depression (high=+0.10), +16 deg elevation (low=-0.28)
                pitch_limits=lambda y: (-0.28, 0.10),
                TURRET=(0., 1.2, 0.), GUN=(0., .25, 0.),
            ),
            speed=0.0,
        )
        ai = TrainingBot(301, difficulty='unicum', vehicle_class='mediumTank')
        # Target sits in the valley at z = 40, y = 0.8.
        aim = (0., 0.8, 40.)
        # On the uphill side of the dune (z = 1), T-72 cannot depress onto the valley target.
        excess_uphill = director._pitch_excess_at(bot, (0., terrain.height(0., 1.), 1.), aim)
        self.assertGreater(excess_uphill, 0.05)
        # Over the crest on the downhill slope (z = 11), the gun easily reaches the valley target.
        excess_downhill = director._pitch_excess_at(bot, (0., terrain.height(0., 11.), 11.), aim)
        self.assertEqual(excess_downhill, 0.0)
        # Pitch-limit tracking triggers after PITCH_BLOCKED_SECONDS (0.75s) and resets when clear.
        for t in (1.0, 1.25, 1.5, 1.8):
            ai.observe_pitch_limit(402, 1, t)
        self.assertEqual(ai.pitch_limit_blocked(402, 1.8), 1)
        ai.observe_pitch_limit(402, 0, 2.0)
        self.assertEqual(ai.pitch_limit_blocked(402, 2.0), 0)

    def test_airborne_aircraft_bot_aims_at_visible_target_without_error(self):
        from unittest.mock import Mock
        jet = SimpleNamespace(
            entity_id=201, team=1, alive=True, flags=0, last_input=0.,
            pose=Pose((0., 60., 0.), 0.),
            definition=SimpleNamespace(flight_kind='jet'),
            gun=SimpleNamespace(set_point=Mock()),
        )
        enemy = SimpleNamespace(
            entity_id=301, team=2, alive=True,
            pose=Pose((0., 5., 180.), 0.),
        )
        ai = TrainingBot(201, difficulty='unicum', vehicle_class='lightTank')
        ai.known = {301: (enemy.pose.position, 10.0)}
        ai.visible = {301}
        world = SimpleNamespace(
            motion={
                201: SimpleNamespace(grounded=False, velocity=(0., 0., 50.)),
                301: SimpleNamespace(grounded=True, velocity=(8., 0., 0.)),
            },
            destroyed=set(),
        )
        arena = SimpleNamespace(
            vehicles={201: jet, 301: enemy},
            training_bots={201: ai},
            players={},
            world=world,
            step_count=0,
            sense_lobby=False,
        )
        director = BotDirector(arena)
        director.navigation = None
        director.phases = {201: 0}
        director._perceive = Mock()
        targets = director.step(10.0)
        self.assertIs(targets[201], enemy)
        jet.gun.set_point.assert_called_once()

    def test_flank_attacker_switches_target_and_triggers_cover_check(self):
        bot = SimpleNamespace(
            entity_id=201, team=1, alive=True, health=1500, max_health=1800,
            pose=Pose((0., 0., 0.), 0.),
        )
        near_bot = SimpleNamespace(
            entity_id=301, team=2, alive=True, health=1600, max_health=1800,
            pose=Pose((0., 0., 45.), 0.),
        )
        flanker = SimpleNamespace(
            entity_id=302, team=2, alive=True, health=1400, max_health=1800,
            pose=Pose((130., 0., 20.), 0.),
        )
        ai = TrainingBot(201, difficulty='unicum', vehicle_class='heavyTank')
        ai.target_id = 301
        ai.visible = {301, 302}
        ai.known = {301: (near_bot.pose.position, 10.), 302: (flanker.pose.position, 10.)}
        ai.next_cover_check = 99.0
        arena = SimpleNamespace(
            vehicles={201: bot, 301: near_bot, 302: flanker},
            training_bots={201: ai},
            players={},
            world=None,
        )
        director = BotDirector(arena)
        # First flank hit immediately switches target from near_bot (45m) to flanker (130m).
        director.observe_incoming_hit(bot, flanker, 10.0, (-1., 0., 0.))
        self.assertEqual(ai.target_id, 302)
        self.assertEqual(ai.attacker_id, 302)
        self.assertEqual(ai.flank_hits, 1)
        # Second unspotted/flank hit resets next_cover_check to seek cover immediately.
        ai.visible.discard(302)
        director.observe_incoming_hit(bot, flanker, 13.0, (-1., 0., 0.))
        self.assertEqual(ai.flank_hits, 2)
        self.assertEqual(ai.next_cover_check, 0.0)

    def test_bundled_player_heatmap_loads_and_resolves_weather_variants(self):
        from solbreaker.bot_heatmap import bundled_player_heatmap, load_player_heatmap, PLAYER_HEATMAPS_ASSET
        if not PLAYER_HEATMAPS_ASSET.is_file():
            self.skipTest('player_heatmaps.json.gz not generated yet')
        bundle = load_player_heatmap(PLAYER_HEATMAPS_ASSET)
        self.assertIsInstance(bundle, dict)
        self.assertGreater(len(bundle), 0)
        sample_key = next(iter(bundle))
        layers = bundled_player_heatmap(sample_key)
        self.assertIsInstance(layers, dict)
        self.assertTrue(any(':' in k for k in layers))
        if 'rudniki' in bundle:
            self.assertIs(bundled_player_heatmap('rudniki_evening'), bundled_player_heatmap('rudniki'))
        self.assertIsNone(bundled_player_heatmap('nonexistent_map_xyz'))


if __name__ == '__main__':
    unittest.main()
