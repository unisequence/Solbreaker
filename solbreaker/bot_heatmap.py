"""Tactical rollout heatmaps and dynamic battle danger heatmaps for training bots.

Computes per-class rollout preference maps directly from the arena's navigation
grid, terrain heights, static collision rays and map objectives, so every map
(including classic 7.8 and custom maps) gets realistic heavy/medium/light/TD
rollouts without hand-authored waypoints. Optional player/replay heatmaps can
be blended on top.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import gzip
import json
import math
from pathlib import Path

import numpy as np

from .roster import TEAM_SIZE

# Default tactical grid resolution (cells per axis). Coarse enough (~10-14 m)
# to capture lanes, ridges, city blocks and flanks in a bounded ray batch.
DEFAULT_GRID = 40
DANGER_GRID = 24
DANGER_HALF_LIFE = 25.0  # seconds

# Class keys used in TacticalHeatmap.class_maps
CLASSES = ('heavyTank', 'mediumTank', 'lightTank', 'AT-SPG')


@dataclass(frozen=True)
class RolloutPlan:
    """Three-stage tactical rollout for one bot: opening -> contest -> push."""
    opening: tuple[float, float, float]
    contest: tuple[float, float, float]
    push: tuple[float, float, float]

    def as_tuple(self) -> tuple[tuple[float, float, float], ...]:
        return (self.opening, self.contest, self.push)


class TacticalHeatmap:
    """Static per-map tactical evaluation grid built from Navigation + Arena."""

    def __init__(
        self,
        bounds: tuple[float, float, float, float],
        grid_n: int,
        walkable_frac: np.ndarray,
        heights: np.ndarray,
        cover_score: np.ndarray,
        open_score: np.ndarray,
        elevation_score: np.ndarray,
        objective_score: np.ndarray,
        overwatch_score: np.ndarray,
        best_world: np.ndarray,
        components: np.ndarray,
        nav,
        spawns: dict[int, tuple[float, float, float]],
        split_spawns: bool,
    ):
        self.bounds = bounds
        self.grid_n = grid_n
        self.walkable_frac = walkable_frac
        self.heights = heights
        self.cover_score = cover_score
        self.open_score = open_score
        self.elevation_score = elevation_score
        self.objective_score = objective_score
        self.overwatch_score = overwatch_score
        # Shape (grid_n, grid_n, 3): exact walkable world (x, y, z) representative per cell
        self.best_world = best_world
        self.components = components
        self._nav = nav
        self.spawns = dict(spawns)
        self.split_spawns = split_spawns
        self.player_layers: dict[tuple[int, str], np.ndarray] = {}
        # Precomputed (team, class) -> 2D float32 score grid in [0, 1]
        self.class_maps: dict[tuple[int, str], np.ndarray] = {}
        self._build_class_maps()

    @classmethod
    def build(
        cls,
        nav,
        spawns: dict[int, tuple[tuple[float, float, float], ...]],
        *,
        objectives: tuple[tuple[float, float], ...] = (),
        world=None,
        grid_n: int = DEFAULT_GRID,
        player_heatmap: dict | None = None,
    ) -> 'TacticalHeatmap':
        """Build a tactical heatmap from a Navigation grid and spawn/objective layout."""
        x0, z0, x1, z1 = nav.bounds
        nz, nx = nav.walkable.shape
        if not nx or not nz:
            raise ValueError('Empty tactical navigation grid')
        g = min(nx, nz, max(8, grid_n))
        # One set of half-open bins for reductions AND representative points.
        # Mixing floor(i*g/n) with floor(k*n/g) shifts non-divisible bins.
        xb = np.arange(g + 1) * nx // g
        zb = np.arange(g + 1) * nz // g

        def reduce_cells(values):
            rows = np.add.reduceat(values, xb[:-1], axis=1, dtype=np.float64)
            return np.add.reduceat(rows, zb[:-1], axis=0).astype(np.float32)

        labels = nav.route_components()
        walk = nav.walkable & (labels != 0) & np.isfinite(nav.heights)
        total = np.outer(np.diff(zb), np.diff(xb)).astype(np.float32)
        count = reduce_cells(walk)
        walkable_frac = count / total
        mean_h = reduce_cells(np.where(walk, nav.heights, 0.)) / np.maximum(1., count)

        # The footprint margin at the edge of the map is not a building.
        obs = nav.base.copy()
        margin = max(0, math.ceil(nav.radius / nav.cell - .5))
        if margin:
            obs[:margin] = obs[-margin:] = False
            obs[:, :margin] = obs[:, -margin:] = False
        # Separable radius-two dilation, no wrap-around between map edges.
        near = obs.copy()
        for d in (1, 2):
            near[:, d:] |= obs[:, :-d]
            near[:, :-d] |= obs[:, d:]
        around = near.copy()
        for d in (1, 2):
            around[d:] |= near[:-d]
            around[:-d] |= near[d:]
        cover_score = reduce_cells(walk & around) / np.maximum(1., count)
        # Openness: high walkability with few obstacles inside and around
        open_score = np.where(
            walkable_frac >= 0.45,
            np.clip(walkable_frac * (1.0 - 0.85 * cover_score), 0.0, 1.0),
            0.0,
        )

        # 3. Local elevation advantage (height above local 7x7 neighborhood mean)
        valid_mask = (count > 0).astype(np.float32)
        local_sum = _box_blur(mean_h * valid_mask, radius=3)
        local_cnt = np.maximum(1. / 49., _box_blur(valid_mask, radius=3))
        local_avg = local_sum / local_cnt
        rel_h = np.where(valid_mask > 0.5, mean_h - local_avg, 0.0)
        h_scale = max(2.5, float(np.percentile(np.abs(rel_h[valid_mask > 0.5]), 90)) if np.any(valid_mask > 0.5) else 4.0)
        elevation_score = np.where(
            valid_mask > 0.5,
            np.clip(0.5 + rel_h / (2.0 * h_scale), 0.0, 1.0),
            0.0,
        )

        # Pick an exact pathfinding cell. Only bins whose centre is blocked
        # need a local scan, with row-major tie breaking.
        ix, iz = np.meshgrid((xb[1:] + xb[:-1]) // 2, (zb[1:] + zb[:-1]) // 2)
        gz, gx = np.nonzero((count > 0) & ~walk[iz, ix])
        if gz.size:
            # Vectorize the blocked-centre fallback on dense city maps.
            # The padded windows are at most ceil(nz/g) x ceil(nx/g).
            dz, dx = np.indices((math.ceil(nz / g), math.ceil(nx / g)))
            zs = zb[gz, None] + dz.ravel()
            xs = xb[gx, None] + dx.ravel()
            inside = (zs < zb[gz + 1, None]) & (xs < xb[gx + 1, None])
            inside &= walk[zs.clip(max=nz-1), xs.clip(max=nx-1)]
            d2 = ((2*zs + 1 - (zb[gz, None] + zb[gz + 1, None]))**2
                  + (2*xs + 1 - (xb[gx, None] + xb[gx + 1, None]))**2)
            best = np.where(inside, d2, np.inf).argmin(axis=1)
            which = np.arange(gz.size), best
            iz[gz, gx], ix[gz, gx] = zs[which], xs[which]
        components = np.where(count > 0, labels[iz, ix], 0)
        xx = x0 + (ix + .5) * nav.cell
        zz = z0 + (iz + .5) * nav.cell
        best_world = np.stack((xx, nav.heights[iz, ix], zz), axis=-1)
        best_world[count == 0] = 0.

        # Score the actual point we will drive to.
        objective_score = np.zeros((g, g), dtype=np.float32)
        if objectives:
            sigma = max(45.0, min(x1 - x0, z1 - z0) * 0.14)
            inv2s2 = 1.0 / (2.0 * sigma * sigma)
            for ox, oz in objectives:
                d2 = (xx - ox) ** 2 + (zz - oz) ** 2
                objective_score = np.maximum(objective_score, np.exp(-d2 * inv2s2).astype(np.float32))
        objective_score = np.where(valid_mask > 0.5, objective_score, 0.0)

        # A river, cliffs or a tight city block can separate major parts of
        # the formation. Use the actual spawn cells, not the centroid, which
        # can fall in a wall or a gap between components.
        spawn_centers: dict[int, tuple[float, float, float]] = {}
        spawn_components = set()
        for team, pts in spawns.items():
            if pts:
                spawn_centers[team] = tuple(sum(p[i] for p in pts) / len(pts) for i in range(3))
                spawn_components.update(nav.start_component(p) for p in pts)

        # 6. Overwatch sightlines via a single bounded static-ray batch
        overwatch_score = np.zeros((g, g), dtype=np.float32)
        if world is not None and hasattr(world, '_static_rays') and np.any(valid_mask > 0.5):
            overwatch_score = cls._compute_overwatch(
                world, valid_mask, elevation_score, cover_score, best_world,
                spawn_centers, objectives, g,
            )
        else:
            overwatch_score = np.clip(0.65 * elevation_score + 0.35 * open_score, 0.0, 1.0)

        hm = cls(
            bounds=(x0, z0, x1, z1),
            grid_n=g,
            walkable_frac=walkable_frac,
            heights=mean_h,
            cover_score=cover_score,
            open_score=open_score,
            elevation_score=elevation_score,
            objective_score=objective_score,
            overwatch_score=overwatch_score,
            best_world=best_world,
            components=components,
            nav=nav,
            spawns=spawn_centers,
            split_spawns=len(spawn_components - {0}) > 1,
        )
        if player_heatmap:
            hm.apply_player_heatmap(player_heatmap)
        return hm

    @staticmethod
    def _compute_overwatch(
        world,
        valid_mask: np.ndarray,
        elevation_score: np.ndarray,
        cover_score: np.ndarray,
        best_world: np.ndarray,
        spawns: dict[int, tuple[float, float, float]],
        objectives: tuple[tuple[float, float], ...],
        g: int,
    ) -> np.ndarray:
        """Sample line-of-sight from candidate vantage cells to key map targets."""
        # Build up to 8 key target points across center, flanks and objectives
        targets: list[tuple[float, float, float]] = []
        valid_cells = np.argwhere(valid_mask > 0.5)
        if len(valid_cells) == 0:
            return np.zeros((g, g), dtype=np.float32)

        pts = best_world[valid_cells[:, 0], valid_cells[:, 1]]
        for ox, oz in objectives[:4]:
            # Nearest valid cell height
            k = int(np.argmin((pts[:, 0] - ox) ** 2 + (pts[:, 2] - oz) ** 2))
            targets.append((float(ox), float(pts[k, 1]) + 1.5, float(oz)))

        if 1 in spawns and 2 in spawns:
            s1, s2 = spawns[1], spawns[2]
            dx, dz = s2[0] - s1[0], s2[2] - s1[2]
            length = max(1.0, math.hypot(dx, dz))
            nx, nz = -dz / length, dx / length
            for t, lat in ((0.5, 0.0), (0.5, 0.25), (0.5, -0.25), (0.35, 0.0), (0.65, 0.0)):
                if len(targets) >= 8:
                    break
                tx = s1[0] + dx * t + nx * length * lat
                tz = s1[2] + dz * t + nz * length * lat
                k = int(np.argmin((pts[:, 0] - tx) ** 2 + (pts[:, 2] - tz) ** 2))
                targets.append((float(pts[k, 0]), float(pts[k, 1]) + 1.5, float(pts[k, 2])))

        if not targets:
            return np.clip(0.65 * elevation_score, 0.0, 1.0)

        # Select top ~48 candidate vantage cells by elevation + moderate cover
        priority = (0.65 * elevation_score + 0.35 * cover_score) * valid_mask
        # Keep coverage across both spawns even on a flat map. Stable order
        # avoids NumPy-version-dependent tie breaks between identical scores.
        chosen = []
        tiles = set()
        for idx in np.argsort(-priority.ravel(), kind='stable'):
            if priority.flat[idx] <= .05:
                break
            gz, gx = divmod(int(idx), g)
            tile = (gz * 6 // g, gx * 8 // g)
            if tile not in tiles:
                tiles.add(tile)
                chosen.append((gz, gx))
                if len(chosen) == 48:
                    break

        if not chosen:
            return np.zeros((g, g), dtype=np.float32)

        origins = []
        ends = []
        for gz, gx in chosen:
            ox, oy, oz = best_world[gz, gx]
            for tx, ty, tz in targets:
                origins.append((float(ox), float(oy) + 1.6, float(oz)))
                ends.append((tx, ty, tz))

        hits = world._static_rays(origins, ends)
        n_tgt = len(targets)
        raw = np.zeros((g, g), dtype=np.float32)
        for ci, (gz, gx) in enumerate(chosen):
            clear = 0
            base = ci * n_tgt
            for ti in range(n_tgt):
                h = hits[base + ti]
                if h[0] < 0 or h[2] >= 0.985:
                    clear += 1
            raw[gz, gx] = clear / float(n_tgt)

        # Gently diffuse to immediate walkable neighbors so ridges form coherent zones
        diffused = _box_blur(raw, radius=1)
        result = np.where(valid_mask > 0.5, np.maximum(raw, 0.7 * diffused), 0.0)
        mx = float(result.max())
        return (result / mx).astype(np.float32) if mx > 1e-6 else result.astype(np.float32)

    def _axis_fields(self, team: int) -> tuple[np.ndarray, np.ndarray]:
        """Return (progress in [0,1], signed lateral in [-1,1]) along team's attack axis."""
        g = self.grid_n
        xx, zz = self.best_world[..., 0], self.best_world[..., 2]

        own = self.spawns.get(team)
        enemy = self.spawns.get(3 - team)
        if own is None or enemy is None:
            return np.full((g, g), 0.5, dtype=np.float32), np.zeros((g, g), dtype=np.float32)

        dx, dz = enemy[0] - own[0], enemy[2] - own[2]
        length = max(1.0, math.hypot(dx, dz))
        fx, fz = dx / length, dz / length
        rx, rz = -fz, fx
        half_w = max(40.0, length * 0.45)

        progress = ((xx - own[0]) * fx + (zz - own[2]) * fz) / length
        lateral = ((xx - own[0]) * rx + (zz - own[2]) * rz) / half_w
        return np.clip(progress, -0.2, 1.2).astype(np.float32), np.clip(lateral, -1.5, 1.5).astype(np.float32)

    def _build_class_maps(self) -> None:
        valid = self.components != 0
        for team in (1, 2):
            if team not in self.spawns or (3 - team) not in self.spawns:
                continue
            prog, lat = self._axis_fields(team)
            abs_lat = np.abs(lat)

            # Heavy: hard cover + objectives near the main front (t ~ 0.50)
            heavy_band = np.exp(-((prog - 0.50) / 0.17) ** 2)
            heavy = heavy_band * (
                0.44 * self.cover_score
                + 0.31 * self.objective_score
                + 0.15 * self.elevation_score
                + 0.10 * self.walkable_frac
            )

            # Medium: flanks + elevation + mobility corridors (t ~ 0.54)
            med_band = np.exp(-((prog - 0.54) / 0.19) ** 2)
            flank_bonus = np.clip(abs_lat / 0.85, 0.0, 1.0)
            med = med_band * (
                0.30 * flank_bonus
                + 0.26 * self.elevation_score
                + 0.20 * self.open_score
                + 0.16 * self.objective_score
                + 0.08 * self.cover_score
            )

            # Light: wide flanks + high overwatch / spotting ridges (t ~ 0.58)
            lt_band = np.exp(-((prog - 0.58) / 0.18) ** 2)
            lt = lt_band * (
                0.34 * self.overwatch_score
                + 0.30 * flank_bonus
                + 0.22 * self.elevation_score
                + 0.14 * self.open_score
            )

            # AT-SPG: second-line overwatch + cover behind the front (t ~ 0.40)
            td_band = np.exp(-((prog - 0.40) / 0.14) ** 2)
            td = td_band * (
                0.44 * self.overwatch_score
                + 0.28 * self.elevation_score
                + 0.22 * self.cover_score
                + 0.06 * self.walkable_frac
            )

            for cls_name, band, raw in (
                ('heavyTank', heavy_band, heavy),
                ('mediumTank', med_band, med),
                ('lightTank', lt_band, lt),
                ('AT-SPG', td_band, td),
            ):
                grid = np.where(valid, raw, 0.0).astype(np.float32)
                mx = float(grid.max())
                if mx > 1e-6:
                    grid /= mx
                # Blend optional player/replay heatmap if present, weighted by
                # the class frontline band so spawn-exit traffic selects flanks
                # without pulling opening rollouts back to base.
                player_grid = self.player_layers.get((team, cls_name))
                if player_grid is not None and player_grid.shape == grid.shape:
                    shaped = np.where(valid, player_grid * band, 0.0).astype(np.float32)
                    pmx = float(shaped.max())
                    if pmx > 1e-6:
                        shaped /= pmx
                    grid = np.where(valid, 0.75 * grid + 0.25 * shaped, 0.0).astype(np.float32)
                    mx2 = float(grid.max())
                    if mx2 > 1e-6:
                        grid /= mx2
                self.class_maps[(team, cls_name)] = grid

    def apply_player_heatmap(self, payload: dict) -> None:
        """Blend optional recorded player/replay heatmap grids (team, class -> 2D list)."""
        if not isinstance(payload, dict):
            return
        g = self.grid_n
        for key, raw in payload.items():
            if not isinstance(key, str) or ':' not in key:
                continue
            team_s, cls_name = key.split(':', 1)
            try:
                team = int(team_s)
            except ValueError:
                continue
            if team not in (1, 2) or cls_name not in CLASSES:
                continue
            try:
                with np.errstate(over='ignore', invalid='ignore'):
                    arr = np.asarray(raw, dtype=np.float32)
            except (ValueError, TypeError, OverflowError):
                continue
            if arr.ndim != 2 or not arr.size or not np.isfinite(arr).all() or np.any(arr < 0):
                continue
            if arr.shape != (g, g):
                arr = _resample_2d(arr, g, g)
            mx = float(arr.max())
            if mx > 1e-6:
                self.player_layers[(team, cls_name)] = arr / mx
            else:
                self.player_layers.pop((team, cls_name), None)
        self._build_class_maps()

    def plan_rollout(
        self,
        team: int,
        bots: list[tuple[int, str, tuple[float, float, float]]],
        *,
        seed: int = 0,
    ) -> dict[int, RolloutPlan]:
        """Assign spaced, class-appropriate 3-stage rollouts for a team's bots.

        ``bots`` is a list of ``(entity_id, vehicle_class, spawn_pos)``.
        """
        if team not in self.spawns or (3 - team) not in self.spawns:
            return {}
        g = self.grid_n
        x0, z0, x1, z1 = self.bounds
        map_span = max(80.0, math.hypot(x1 - x0, z1 - z0))
        min_sep = max(18.0, min(34.0, map_span * 0.065))
        own, enemy = self.spawns[team], self.spawns[3 - team]
        dx, dz = enemy[0] - own[0], enemy[2] - own[2]
        length = math.hypot(dx, dz)
        if length < 1.:
            return {}
        x, z = self.best_world[..., 0], self.best_world[..., 2]
        forward = ((x - own[0]) * dx + (z - own[2]) * dz) / length
        prog = np.clip(forward / length, -.2, 1.2).astype(np.float32)
        # Keep subsequent stages on the same flank when scores are close.
        across = ((z - own[2]) * dx - (x - own[0]) * dz) / length
        spread = max(40., length * .35)
        contest_value = .45*self.objective_score + .30*self.cover_score + .25*self.elevation_score + .15
        contests = {t: np.exp(-((prog - t) / .18)**2) * contest_value for t in (.52, .72, .76)}
        push = np.exp(-((prog - .90) / .14)**2) * (
            .5*self.walkable_frac + .3*self.cover_score + .2*self.objective_score)
        rng = np.random.default_rng((seed + team * 997) % (1 << 64))
        plans = {}
        # Min squared distance to an already assigned ally, per stage.
        separation = np.full((3, g, g), np.inf)
        priority = {'AT-SPG': 0, 'heavyTank': 1, 'mediumTank': 2, 'lightTank': 3}
        # Score shared firing positions once. A smaller hull can reach them
        # through a different component, whose labels are private to its grid.
        components = {self._nav: self.components}
        for eid, kind, spawn in sorted(bots, key=lambda row: (priority.get(row[1], 2), row[0])):
            grid = self._nav.for_actor(eid)
            component = grid.start_component(spawn)
            if not component:
                continue
            if grid not in components:
                cells = self.components != 0
                ix = ((x[cells] - x0) / grid.cell).astype(np.intp)
                iz = ((z[cells] - z0) / grid.cell).astype(np.intp)
                labels = np.zeros_like(self.components)
                labels[cells] = grid.route_components((iz, ix))
                components[grid] = labels
            valid = components[grid] == component
            if not valid.any():
                continue
            kind = kind if kind in CLASSES else 'mediumTank'
            jitter = .88 + .24 * rng.random((g, g))
            if self.split_spawns and len(bots) > TEAM_SIZE:
                # Favour the starting side of the formation when a large
                # team cannot cross freely. Fan out the outer ranks, while
                # leaving a nonzero score for the only viable detour.
                lane = ((spawn[2] - own[2])*dx - (spawn[0] - own[0])*dz) / length
                bias = .1 + .9 * np.exp(-((across - 1.8*lane) / max(40., length*.17))**2)
            else:
                lane = ((spawn[2] - own[2])*dx - (spawn[0] - own[0])*dz) / length
                lane_bias = .45 + .55 * np.exp(-((across - 1.5*lane) / max(45., length*.25))**2)
                near = np.exp(-((x - spawn[0])**2 + (z - spawn[2])**2) / max(120., map_span*.48)**2)
                bias = lane_bias * (.65 + .35 * near)
            opening = self.class_maps[team, kind] * bias
            contest = contests[.52 if kind == 'AT-SPG' else .72 if kind == 'heavyTank' else .76]
            stages = []
            previous = None
            for stage, score in enumerate((opening, contest, push)):
                allowed = valid
                if previous is not None:
                    # Do not backtrack or chase an unreachable spawn centroid.
                    allowed = valid & (forward >= forward.flat[previous] + 4.)
                    score = score * (.2 + .8 * np.exp(-((across - across.flat[previous]) / spread)**2))
                distance = min_sep * (1. if stage == 0 else .8)
                index = self._pick_spaced(score * jitter, allowed, separation[stage], distance)
                if index is None and stage == 1:
                    # At the end of an isolated flank, cover another sector
                    # along the same front instead of patrolling a single cell.
                    along = valid & (np.abs(forward - forward.flat[previous]) <= min_sep * .5)
                    along &= np.abs(across - across.flat[previous]) >= min_sep
                    along &= separation[0] >= min_sep**2
                    index = self._pick_spaced(opening * jitter, along, separation[stage], distance)
                if index is None:
                    if previous is None:
                        break
                    index = previous  # End of a cul-de-sac or a very small component.
                point = tuple(map(float, self.best_world.reshape(-1, 3)[index]))
                stages.append(point)
                np.minimum(separation[stage], (x - point[0])**2 + (z - point[2])**2, out=separation[stage])
                previous = index
            if stages:
                plans[eid] = RolloutPlan(*stages)
        return plans

    @staticmethod
    def _pick_spaced(score, valid, squared_distances, min_sep):
        """Examine all cells. Relax spacing only if the lane is too narrow."""
        for limit in (min_sep, min_sep * .65, min_sep * .35, 0.):
            masked = np.where(valid & (squared_distances >= limit**2), score, 0.)
            index = int(masked.argmax())
            if masked.flat[index] > 0.:
                return index
        return None


class DangerHeatmap:
    """Dynamic per-team combat danger grid tracking spots, shots and ally deaths."""

    def __init__(self, bounds: tuple[float, float, float, float], grid_n: int = DANGER_GRID):
        self.bounds = bounds
        self.grid_n = max(8, grid_n)
        self.x0, self.z0, self.x1, self.z1 = bounds
        self.inv_w = self.grid_n / max(1.0, self.x1 - self.x0)
        self.inv_d = self.grid_n / max(1.0, self.z1 - self.z0)
        self._heat = {
            1: np.zeros((self.grid_n, self.grid_n), dtype=np.float32),
            2: np.zeros((self.grid_n, self.grid_n), dtype=np.float32),
        }
        self._last_decay = {1: 0.0, 2: 0.0}

    def _cell(self, x: float, z: float) -> tuple[int, int]:
        gx = max(0, min(self.grid_n - 1, int((x - self.x0) * self.inv_w)))
        gz = max(0, min(self.grid_n - 1, int((z - self.z0) * self.inv_d)))
        return gz, gx

    def _decay(self, team: int, now: float) -> np.ndarray:
        grid = self._heat[team]
        dt = now - self._last_decay[team]
        if dt > 0.25:
            factor = math.exp(-dt * (math.log(2.0) / DANGER_HALF_LIFE))
            grid *= factor
            self._last_decay[team] = now
        return grid

    def _splat(self, team: int, x: float, z: float, amount: float, now: float) -> None:
        if team not in self._heat:
            return
        grid = self._decay(team, now)
        gz, gx = self._cell(x, z)
        grid[gz, gx] = min(10.0, grid[gz, gx] + amount)
        # Soft 4-neighbor splash so danger spreads across the immediate corridor
        splash = amount * 0.35
        for dz, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nz, nx = gz + dz, gx + dx
            if 0 <= nz < self.grid_n and 0 <= nx < self.grid_n:
                grid[nz, nx] = min(10.0, grid[nz, nx] + splash)

    def record_spot(self, team: int, position: tuple[float, float, float], now: float, weight: float = 0.45) -> None:
        self._splat(team, position[0], position[2], weight, now)

    def record_shot(self, team: int, position: tuple[float, float, float], now: float, weight: float = 1.2) -> None:
        self._splat(team, position[0], position[2], weight, now)

    def record_death(self, team: int, position: tuple[float, float, float], now: float, weight: float = 2.4) -> None:
        self._splat(team, position[0], position[2], weight, now)

    def heat(self, team: int, position: tuple[float, float, float], now: float) -> float:
        if team not in self._heat:
            return 0.0
        grid = self._decay(team, now)
        gz, gx = self._cell(position[0], position[2])
        return float(grid[gz, gx])


class FlankBalance:
    """Lightweight 3-sector (left / center / right) force balance from public allies and known enemies.

    Recomputed at most once every ``TTL`` seconds per team; zero raycasts,
    never reads unseen enemy poses.
    """
    TTL = 2.0
    MEMORY_SECONDS = 25.0

    def __init__(self, spawns: dict[int, tuple[float, float, float]], map_span: float):
        self.axes: dict[int, tuple[tuple[float, float], tuple[float, float], float]] = {}
        band = max(28.0, map_span * 0.14)
        for team in (1, 2):
            own = spawns.get(team)
            enemy = spawns.get(3 - team)
            if own is None or enemy is None:
                continue
            dx, dz = enemy[0] - own[0], enemy[2] - own[2]
            length = math.hypot(dx, dz)
            if length < 1.0:
                continue
            # Unit lateral vector perpendicular to own -> enemy axis.
            lx, lz = dz / length, -dx / length
            self.axes[team] = ((own[0], own[2]), (lx, lz), band)
        self._cache: dict[int, tuple[float, dict]] = {}

    def sector(self, team: int, position: tuple[float, float, float]) -> int:
        axis = self.axes.get(team)
        if axis is None:
            return 0
        (ox, oz), (lx, lz), band = axis
        across = (position[0] - ox) * lx + (position[2] - oz) * lz
        if across < -band:
            return -1
        if across > band:
            return 1
        return 0

    def snapshot(self, arena, team: int, now: float) -> dict | None:
        if team not in self.axes:
            return None
        cached = self._cache.get(team)
        if cached is not None and now - cached[0] < self.TTL:
            return cached[1]
        ally_hp = {-1: 0.0, 0: 0.0, 1: 0.0}
        ally_pos: dict[int, list[tuple[int, tuple[float, float, float]]]] = {-1: [], 0: [], 1: []}
        enemy_seen: dict[int, tuple[float, tuple[float, float, float], float]] = {}
        vehicles = arena.vehicles
        for eid, v in sorted(vehicles.items()):
            if not v.alive or v.team != team:
                continue
            hp = float(getattr(v, 'health', 1000) or 1000)
            sec = self.sector(team, v.pose.position)
            ally_hp[sec] += hp
            ally_pos[sec].append((eid, tuple(v.pose.position)))
        for eid, ai in sorted(getattr(arena, 'training_bots', {}).items()):
            v = vehicles.get(eid)
            if v is None or not v.alive or v.team != team:
                continue
            for enemy_id, (pos, stamp) in ai.known.items():
                if now - stamp > self.MEMORY_SECONDS:
                    continue
                enemy = vehicles.get(enemy_id)
                if enemy is None or not enemy.alive or enemy.team == team:
                    continue
                prev = enemy_seen.get(enemy_id)
                if prev is None or stamp > prev[0]:
                    ehp = float(getattr(enemy, 'health', 1000) or 1000)
                    enemy_seen[enemy_id] = (stamp, pos, ehp)
        enemy_hp = {-1: 0.0, 0: 0.0, 1: 0.0}
        enemy_cnt = {-1: 0, 0: 0, 1: 0}
        for _, pos, ehp in enemy_seen.values():
            sec = self.sector(team, pos)
            enemy_hp[sec] += ehp
            enemy_cnt[sec] += 1
        data = dict(ally_hp=ally_hp, enemy_hp=enemy_hp, enemy_cnt=enemy_cnt, ally_pos=ally_pos)
        self._cache[team] = (now, data)
        return data

    def reinforce_goal(self, arena, bot, ai, now: float) -> tuple[float, float, float] | None:
        """If bot's flank is clear while another flank is losing, return an ally anchor there."""
        snap = self.snapshot(arena, bot.team, now)
        if snap is None:
            return None
        my_sec = self.sector(bot.team, bot.pose.position)
        if snap['enemy_hp'][my_sec] > 0.0:
            return None
        best = None
        for sec in (-1, 0, 1):
            if sec == my_sec:
                continue
            ehp = snap['enemy_hp'][sec]
            ahp = snap['ally_hp'][sec]
            allies = snap['ally_pos'][sec]
            if ehp <= 0.0 or not allies or ehp < ahp * 0.65:
                continue
            deficit = ehp - ahp
            if best is None or deficit > best[0]:
                # Pick the ally closest to bot on the losing flank deterministically.
                bx, _, bz = bot.pose.position
                anchor = min(allies, key=lambda row: ((row[1][0] - bx)**2 + (row[1][2] - bz)**2, row[0]))[1]
                best = (deficit, anchor)
        return best[1] if best is not None else None

    def outnumbered(self, arena, team: int, position: tuple[float, float, float], now: float) -> bool:
        snap = self.snapshot(arena, team, now)
        if snap is None:
            return False
        sec = self.sector(team, position)
        return snap['enemy_cnt'][sec] >= 2 and snap['enemy_hp'][sec] > snap['ally_hp'][sec] * 1.8


def _box_blur(arr: np.ndarray, radius: int) -> np.ndarray:
    """Fast 2D box average via integral image (no scipy dependency)."""
    h, w = arr.shape
    r = max(1, radius)
    padded = np.pad(arr, ((r, r), (r, r)), mode='edge')
    csum = np.zeros((h + 2 * r + 1, w + 2 * r + 1), dtype=np.float64)
    csum[1:, 1:] = np.cumsum(np.cumsum(padded, axis=0, dtype=np.float64), axis=1)
    win = csum[2 * r + 1:, 2 * r + 1:] - csum[:-2 * r - 1, 2 * r + 1:] - csum[2 * r + 1:, :-2 * r - 1] + csum[:-2 * r - 1, :-2 * r - 1]
    area = float((2 * r + 1) ** 2)
    return (win / area).astype(np.float32)


def _resample_2d(arr: np.ndarray, out_h: int, out_w: int) -> np.ndarray:
    """Nearest/bilinear-free simple grid resampling for optional player heatmaps."""
    in_h, in_w = arr.shape
    ys = np.minimum(in_h - 1, (np.arange(out_h) * in_h) // out_h)
    xs = np.minimum(in_w - 1, (np.arange(out_w) * in_w) // out_w)
    return arr[np.ix_(ys, xs)].astype(np.float32)


PLAYER_HEATMAPS_ASSET = Path(__file__).resolve().parent / 'assets' / 'player_heatmaps.json.gz'


def load_player_heatmap(path: Path) -> dict | None:
    """Load an optional recorded player heatmap JSON (or .json.gz) file if present."""
    p = Path(path)
    try:
        if p.suffix == '.gz':
            with gzip.open(p, 'rt', encoding='utf-8') as f:
                data = json.load(f)
        else:
            data = json.loads(p.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, TypeError, RecursionError):
        return None


@lru_cache(maxsize=1)
def _bundled_player_heatmaps() -> dict[str, dict]:
    data = load_player_heatmap(PLAYER_HEATMAPS_ASSET)
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}


def bundled_player_heatmap(map_key: str | None) -> dict | None:
    """Return bundled real-player tactical heatmap layers for ``map_key``, if available."""
    if not map_key or not isinstance(map_key, str):
        return None
    bundle = _bundled_player_heatmaps()
    if not bundle:
        return None
    if map_key in bundle:
        return bundle[map_key]
    from .map_catalog import WEATHER_MAPS
    weather = WEATHER_MAPS.get(map_key)
    if weather is not None:
        return bundle.get(weather[1])
    return None
