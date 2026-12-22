from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from solbreaker import battle, mad_games
from solbreaker.arena import Arena
from solbreaker.arena_owner_game import GameArenaHandler
from solbreaker.collision import Pose
from solbreaker.sense_leakage.match import MODE
from solbreaker.training_config import PROVING_GROUND_KEY, RoomBattleSettings


class MotionFanoutTest(unittest.TestCase):
    def setUp(self):
        accounts = [dict(id=i, nickname=f'Pilot{i}', team=2-i%2) for i in range(1, 5)]
        self.arena = arena = Arena(
            accounts, b'', SimpleNamespace(height=lambda x,z: 0.), now=1., solo=False,
            room_mode=MODE, map_spec=SimpleNamespace(key=PROVING_GROUND_KEY, map_id=107),
            room_settings=RoomBattleSettings(), result_id='1234567890abcdef'*2)
        self.addCleanup(arena.close)
        for i, vehicle in enumerate(arena.vehicles.values()):
            vehicle.pose = Pose((-i, 1.5+i, .3*i), -.2*i, .4*i, -.1*i)
            vehicle.engine_mode = (i, i%2)
        arena._record_motion_frame(1.09)

    def test_owner_reuses_rows_and_keeps_per_viewer_bytes_and_visibility(self):
        arena = self.arena
        cars = tuple(arena.vehicles.values())
        cars[0].sense_spotted_by = {2: 1.}
        cars[1].sense_spotted_by = {3: 1., 4: 1.}
        cars[2].mad_cloaked = True
        cars[3].sense_spotted_by = {1: 1., 2: 1., 3: 1.}
        self.assertTrue(arena.sense_spotting)
        frame = arena.motion_frame
        recipients = (4, 2, 1, 3)
        expected = []
        for account in recipients:
            viewer = arena.players[account]
            world = bytearray()
            for vehicle in cars:
                if mad_games.concealed(vehicle, viewer.team):
                    continue
                entity, sample = vehicle.entity_id, frame.samples[vehicle.entity_id]
                pose = sample.pose
                world += battle.vehicle_snapshot(entity, pose.position, pose.yaw, pose.pitch, pose.roll)
                world += battle.vehicle_property(entity, 2, sample.gun_packed)
                world += battle.vehicle_property(entity, 4, bytes(sample.engine_mode))
            expected.append(battle.motion_messages(arena, viewer, frame, world_messages=world))
        handler = GameArenaHandler(arena, None)
        with patch.object(battle, '_world_motion_row', wraps=battle._world_motion_row) as pack:
            result = handler._motions(recipients, frame)
        self.assertEqual(pack.call_count, len(cars))
        self.assertEqual(tuple(row.account_id for row in result), recipients)
        self.assertEqual([row.body for row in result], expected)
        self.assertTrue(all(row.tick == frame.tick for row in result))

    def test_frame_changes_are_not_cached_across_publications(self):
        arena = self.arena
        car = arena.vehicle_for(1)
        handler = GameArenaHandler(arena, None)
        first = handler._motions((1, 2), arena.motion_frame)
        car.pose = replace(car.pose, position=(99., .25, 16.))
        arena._record_motion_frame(1.12)
        second = handler._motions((1, 2), arena.motion_frame)
        self.assertNotEqual(first[0].body, second[0].body)
        self.assertIn(battle.vehicle_snapshot(car.entity_id, car.pose.position, car.pose.yaw,
                                              car.pose.pitch, car.pose.roll), second[0].body)

    def test_nonfinite_pose_keeps_existing_validation(self):
        with self.assertRaisesRegex(ValueError, 'Non-finite vehicle pose'):
            battle._world_motion_row(200, Pose((0., 1., float('nan')), 0.), b'\0\0', (0, 0))

    def test_motion_packet_bodies_splits_large_bundle_with_1122_gun_yaw_0xa8(self):
        import struct
        from solbreaker.motion import MOTION_PACKET_BODY_LIMIT, motion_packet_bodies, tick_sync

        body = bytearray(tick_sync(7))
        for entity_id in range(200, 230):
            body += battle._world_motion_row(entity_id, Pose((float(entity_id), 1.0, 0.0), 0.25), b'\x00\x00', (1, 0))
        body += b'\x13\xa8' + struct.pack('<f', 0.42)
        body += battle.gun_marker((0.0, 1.0, 0.0), (100.0, 0.0, 0.0), 0.01)
        self.assertGreater(len(body), MOTION_PACKET_BODY_LIMIT)

        packets = motion_packet_bodies(bytes(body))
        self.assertGreaterEqual(len(packets), 2)
        self.assertTrue(all(len(p) <= MOTION_PACKET_BODY_LIMIT and p[:2] == tick_sync(7) for p in packets))
        self.assertEqual(b''.join(p[2:] for p in packets), bytes(body[2:]))

    def test_owner_ticker_centers_phase_and_eliminates_48_16_sawtooth(self):
        import asyncio
        import random
        from types import SimpleNamespace
        from unittest.mock import patch
        from solbreaker.arena_owner import Result
        from solbreaker.arena_owner_transport import ArenaOwnerTransport
        from solbreaker.motion import SIMULATION_INTERVAL, game_tick

        async def run_case():
            STEP = 1.0 / 60.0
            rng = random.Random(42)
            # Start with the worst-case boundary offset (eps0 = 0.75 ms) that previously
            # caused ~26% <24 ms and ~26% >42 ms motion intervals under 0..2 ms OS jitter.
            clock_now = [100.0 + 0.00075]
            started = clock_now[0]
            epoch = started
            last_tick = started
            acc = [0.0]
            step_count = [0]
            last_mt = [-1]
            emits = []
            ticks_seen = [0]

            class FakeRoute:
                arena_id = 'phase-test'
                supports_input_batch = False
                async def request(self, command):
                    nonlocal last_tick
                    now = command.at
                    elapsed = now - last_tick
                    last_tick = now
                    acc[0] += elapsed
                    while acc[0] + 1e-9 >= STEP:
                        acc[0] = max(0.0, acc[0] - STEP)
                        step_count[0] += 1
                        mt = game_tick(started + step_count[0] * STEP, epoch)
                        if mt != last_mt[0]:
                            last_mt[0] = mt
                            emits.append((now, mt))
                    ticks_seen[0] += 1
                    return Result(ticks_seen[0], b'', (), arena_id=self.arena_id)
                async def close(self):
                    pass

            endpoint = SimpleNamespace(clients={})
            transport = ArenaOwnerTransport(
                endpoint, FakeRoute(),
                simulation_debt=lambda: acc[0],
                large_teams=False,
            )

            real_sleep = asyncio.sleep

            async def fake_sleep(delay):
                clock_now[0] += max(0.0, delay) + rng.uniform(0.0, 0.002)
                await real_sleep(0)
                if ticks_seen[0] >= 320:
                    raise asyncio.CancelledError

            with patch('solbreaker.arena_owner_transport.asyncio.sleep', side_effect=fake_sleep):
                transport.start_ticker(SIMULATION_INTERVAL, clock=lambda: clock_now[0])
                try:
                    await transport._ticker
                except asyncio.CancelledError:
                    pass
                await transport.close()

            # After the first 10 ticks of PLL convergence, every 30 Hz motion interval
            # must stay tightly around 33.3 ms with zero 48/16 ms sawtooth excursions.
            settled = emits[10:]
            self.assertGreater(len(settled), 100)
            dts_ms = [(settled[i][0] - settled[i - 1][0]) * 1000.0 for i in range(1, len(settled))]
            self.assertEqual(sum(1 for d in dts_ms if d < 26.0 or d > 40.0), 0,
                             f'Unexpected sawtooth intervals: min={min(dts_ms):.2f}ms max={max(dts_ms):.2f}ms')
            self.assertGreater(acc[0], 0.004)
            self.assertLess(acc[0], 0.013)

        asyncio.run(run_case())
