"""Coordinate Sense Leakage rounds above the per-arena transport and owner."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import asyncio
import math
import os
import random
import time
import uuid
from typing import TYPE_CHECKING

from .match import CAPACITY, DURATION, LOBBY_MODE, MODE

if TYPE_CHECKING:
    from ..arena import Arena
    from ..battle_setup import RoomLineup
    from ..map_prewarm import Demand, MapPrewarm
    from ..training_config import RoomBattleSettings
    from ..vehicle_data import VehicleDefinition

LOBBY_SECONDS = 30
# Full-size playable maps: 30 standard, 3 event (70-72), 3 classic 2014 (83/85/89),
# and Proving Ground (107). Excludes 5v5 Skirmish sub-maps (44-62), weather
# duplicates (101-106), private user_map (100), and the voting lobby (108).
ROTATION_MAPS = (
    1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
    19, 20, 21, 23, 25, 26, 27, 30, 31, 35, 38, 39, 40, 42, 43,
    70, 71, 72,
    83, 85, 89,
    107,
)
ACCOUNT_BRIDGE_GRACE = 25.
BALLOT_RESULT_SECONDS = 1.25


@dataclass
class Member:
    account_id: int
    definition: VehicleDefinition
    inventory: dict | None
    consumables: tuple
    account_ready: bool = True
    in_arena: bool = False
    disconnected_until: float = 0.


@dataclass
class SenseSession:
    tier: int
    bot_target: int
    members: dict[int, Member]
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    arena: Arena | None = None
    destination: tuple[str, int] | None = None
    bridge_deadline: float = 0.
    ballot: tuple[int, ...] = ()
    votes: dict[int, int] = field(default_factory=dict)
    vote_deadline: float = 0.
    show_winner_until: float = 0.
    vote_display: dict[int, tuple] = field(default_factory=dict)
    prewarm: tuple[MapPrewarm, Demand] | None = None
    joining: asyncio.Task | None = None
    round: int = 0
    ready_members: set[int] = field(default_factory=set)
    room_id: str | None = None
    room_settings: RoomBattleSettings | None = None
    lineup: RoomLineup | None = None

    def tally(self):
        return tuple(sum(vote == index for vote in self.votes.values())
                     for index in range(len(self.ballot)))

    def winner(self):
        counts = self.tally()
        return random.choice([map_id for map_id, count in zip(self.ballot, counts)
                              if count == max(counts)])


class SenseSessions:
    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.sessions = {}
        self.membership = {}
        self.next_tick = 0.
        from ..runtime_config import RuntimeConfig
        bots = RuntimeConfig.from_env().sense_bots
        if bots not in ('0', '1'):
            raise ValueError('SOLBREAKER_SENSE_BOTS must be 0 or 1')
        self.bots_enabled = bots == '1'
        self.lobby_seconds = LOBBY_SECONDS

    @property
    def available(self):
        from ..lobbymap import MAP_ID
        return MAP_ID in self.endpoint.map_catalog and len(self.map_pool()) >= 3

    def map_pool(self):
        from ..map_catalog import map_team_capacity
        errors = getattr(self.endpoint, 'map_spec_errors', ())
        return [key for key in ROTATION_MAPS if key in self.endpoint.map_catalog
                and key not in errors and map_team_capacity(key) >= 7]

    def choose_first_map(self):
        pool = self.map_pool()
        if not pool:
            raise ValueError('The sense leakage maps are unavailable')
        return random.choice(pool)

    def _emit(self, session, event, **values):
        self.endpoint.server.event('sense_session_' + event, session_id=session.id,
                                   round=session.round, **values)

    def _client(self, account_id):
        return next(((addr, client) for addr, client in self.endpoint.clients.items()
                     if client.account_id == account_id), (None, None))

    def _find(self, tier):
        return next((s for s in self.sessions.values()
                     if s.room_id is None and s.tier == tier and len(s.members) < CAPACITY), None)

    def available_seats(self, tier):
        session = self._find(tier)
        return CAPACITY - len(session.members) if session else CAPACITY

    def start_queue(self, tier, waiting, first_map=None):
        members = [self.endpoint.sense_member(client.account_id) for _, client in waiting]
        session = self._find(tier)
        if len(members) + (len(session.members) if session else 0) > CAPACITY:
            raise ValueError('The Sense Leakage session has no available seat')
        if session is None:
            if first_map is None:
                first_map = self.choose_first_map()
            session = SenseSession(tier, CAPACITY if self.bots_enabled else 0, {})
            self.sessions[session.id] = session
            session.destination = (MODE, first_map)
            session.bridge_deadline = time.monotonic()
        for member in members:
            session.members[member.account_id] = member
            self.membership[member.account_id] = session
        try:
            self._advance(session, time.monotonic())
        except Exception:
            for member in members:
                self.remove(member.account_id)
            raise

    def start_room(self, room, account_ids, bot_counts):
        if not self.available:
            raise ValueError('The Sense Leakage lobby is unavailable')
        total = len(account_ids) + sum(bot_counts)
        if total > CAPACITY:
            raise ValueError(f'This room supports up to {CAPACITY} battle participants')
        members = {account_id: self.endpoint.sense_member(account_id) for account_id in account_ids}
        tiers = {member.definition.tier for member in members.values()}
        if len(tiers) != 1:
            raise ValueError('Choose vehicles of the same tier for sense leakage')
        session = SenseSession(tiers.pop(), total if any(bot_counts) else 0,
                               members, room_id=room.id, room_settings=room.battle_settings,
                               lineup=room.lineup if room.lineup.custom else None)
        session.destination = (MODE, room.map_id)
        session.bridge_deadline = time.monotonic()
        self.sessions[session.id] = session
        self.membership.update((account_id, session) for account_id in members)
        try:
            self._open_world(session, tuple(members.values()))
        except Exception:
            for account_id in tuple(members):
                self.remove(account_id)
            raise
        return session.arena

    def room_session(self, room_id):
        return next((session for session in self.sessions.values()
                     if session.room_id == room_id), None)

    def join_room(self, session, account_id):
        previous = self.membership.get(account_id)
        if previous is session:
            return
        if previous is not None or len(session.members) >= CAPACITY:
            raise ValueError('The Sense Leakage session has no available seat')
        member = self.endpoint.sense_member(account_id)
        if member.definition.tier != session.tier:
            raise ValueError('Choose a vehicle of the same tier for sense leakage')
        session.members[account_id] = member
        self.membership[account_id] = session

    def _release_prewarm(self, session):
        if session.prewarm is not None:
            scheduler, demand = session.prewarm
            scheduler.release(demand)
            session.prewarm = None

    def close(self):
        for session in tuple(self.sessions.values()):
            self._release_prewarm(session)
            if session.joining is not None:
                session.joining.cancel()
        self.sessions.clear()
        self.membership.clear()

    def remove(self, account_id):
        session = self.membership.pop(account_id, None)
        if session is None:
            return
        session.members.pop(account_id, None)
        session.vote_display.pop(account_id, None)
        session.votes.pop(account_id, None)
        session.ready_members.discard(account_id)
        self._emit(session, 'leave', account_id=account_id)
        if not session.members:
            self._release_prewarm(session)
            self.sessions.pop(session.id, None)

    def dropped(self, client, reason, now):
        session = self.membership.get(client.account_id)
        if session is None:
            return
        if not self.endpoint._transport_loss(reason):
            self.remove(client.account_id)
            return
        member = session.members[client.account_id]
        member.disconnected_until = now + self.endpoint.RECONNECT_GRACE
        member.account_ready = False
        session.vote_display.pop(client.account_id, None)
        session.votes.pop(client.account_id, None)
        session.ready_members.discard(client.account_id)

    def resume_account(self, client, now):
        """Set up Account when an arena-scoped reconnect lease can no longer be used."""
        session = self.membership.get(client.account_id)
        if session is None:
            return False
        member = session.members[client.account_id]
        if member.disconnected_until and member.disconnected_until <= now:
            self.remove(client.account_id)
            return False
        arena = session.arena
        if (arena is not None and not arena.finished_at and session.destination is None
                and self.endpoint._claim_reconnect(client, now)):
            member.disconnected_until = 0.
            return True
        member.disconnected_until = 0.
        member.account_ready = member.in_arena = False
        self.endpoint._reconnects().pop(client.account_id, None)
        client.phase = 'account_pending'
        client.sense_handoff = (arena is not None and arena.room_mode == LOBBY_MODE
                                and session.destination is not None)
        return True

    def account_ready(self, client):
        session = self.membership.get(client.account_id)
        if session is None:
            return
        member = session.members[client.account_id]
        if not member.in_arena and not member.account_ready:
            member.account_ready = True
            self._emit(session, 'account_ready', account_id=client.account_id)
            if (session.arena is not None and session.arena.room_mode == LOBBY_MODE
                    and session.destination is not None):
                # Account's first notification can arrive before the hangar
                # queue controller is subscribed. Refresh it once at readiness.
                addr, _ = self._client(client.account_id)
                self.endpoint.sense_wait_for_map(addr, client)

    def returning(self, client, arena, transfer):
        session = self.membership.get(client.account_id)
        if session is None or session.arena is not arena:
            return False
        if transfer or arena.room_mode == MODE and arena.finished_at:
            if session.destination is None:
                self._end_round(session)
            member = session.members[client.account_id]
            member.account_ready = member.in_arena = False
            # FFA already has its native results covering this transition.
            return arena.room_mode == LOBBY_MODE
        self.remove(client.account_id)
        return False

    def _detach_disconnected(self, session, now):
        arena = session.arena
        for account_id, player in tuple(arena.players.items()):
            _, client = self._client(account_id)
            if not player.attached or client is not None and client.arena_id == arena.result_id:
                continue
            self.endpoint._reconnects().pop(account_id, None)
            if getattr(arena, 'owner_backed', False):
                self.endpoint.owner_service.disconnect(arena, account_id)
            else:
                arena.leave(account_id, now=now, reason='disconnect')
        if not getattr(arena, 'owner_backed', False):
            self.endpoint.flush_arena(arena)
            self.endpoint.arenas.remove_if_empty(arena)

    def _end_round(self, session):
        from ..lobbymap import MAP_ID
        pool = self.map_pool()
        if len(pool) < 3:
            raise ValueError('Sense Leakage needs three available rotation maps')
        current = session.arena.map_id if session.arena is not None else None
        candidates = [key for key in pool if key != current] if len(pool) > 3 else pool
        session.ballot = tuple(random.sample(candidates, 3))
        session.votes.clear()
        session.vote_display.clear()
        session.vote_deadline = 0.
        session.destination = (LOBBY_MODE, MAP_ID)
        session.bridge_deadline = time.monotonic() + ACCOUNT_BRIDGE_GRACE
        self._detach_disconnected(session, time.monotonic())

    def _announce_votes(self, session, now, *, final=False):
        from ..lobbymap import VOTE_CENTERS, VOTE_RADIUS
        from ..sandbox import lobby_vote_message
        arena = session.arena
        seconds = max(0, math.ceil(session.vote_deadline - now))
        for voter, point in arena.sense_rules.vote_positions():
            for index, (x, z) in enumerate(VOTE_CENTERS):
                if (point[0] - x)**2 + (point[2] - z)**2 <= VOTE_RADIUS**2:
                    if session.votes.get(voter) != index:
                        session.votes[voter] = index
                        self._emit(session, 'vote', voter=voter, candidate=session.ballot[index])
                    break
        live_bots = {-entity for entity in arena.training_bots}
        session.votes = {voter: vote for voter, vote in session.votes.items()
                         if voter > 0 or voter in live_bots}
        counts = session.tally()
        winner = session.winner() if final else None
        display = (counts, seconds, winner)
        for account_id in session.members:
            addr, client = self._client(account_id)
            player = arena.players.get(account_id)
            if (client is None or client.arena_id != arena.result_id or not client.battle_spawned
                    or player is None or not player.loaded or client.reliable_window_used > 220
                    or session.vote_display.get(account_id) == display):
                continue
            self.endpoint.send(addr, client, lobby_vote_message(arena, session.ballot, counts,
                                                               seconds, winner=winner))
            session.vote_display[account_id] = display
        return winner

    def _prepare_candidates(self, session):
        prewarm = getattr(self.endpoint, 'map_prewarm', None)
        if prewarm is None or not session.ballot:
            return
        if session.prewarm is not None:
            _, demand = session.prewarm
            if not demand.ready.done():
                return
            self._release_prewarm(session)
        for map_id in session.ballot:
            if map_id in self.endpoint.map_spec_errors:
                continue
            job = prewarm.jobs.get(map_id)
            if job is not None and job.state in ('ready', 'failed'):
                continue
            try:
                spec = self.endpoint.resolve_map_spec(map_id)
            except (OSError, ValueError) as exc:
                self.endpoint.map_spec_errors[map_id] = (type(exc), exc.args)
                self._emit(session, 'map_prepare_failed', map_id=map_id, reason=str(exc))
                continue
            demand = prewarm.request(spec)
            if demand is not None:
                session.prewarm = (prewarm, demand)
            return

    def _open_world(self, session, cohort):
        from ..training_config import RoomBattleSettings
        mode, map_id = session.destination
        teams = [1 + i % 2 for i in range(len(cohort))]
        total = max(session.bot_target, len(cohort))
        bot_counts = ((total + 1)//2 - teams.count(1), total//2 - teams.count(2))
        room_settings = replace(session.room_settings or RoomBattleSettings(),
                                unlimited_lives=mode == MODE, large_teams=False,
                                minutes=DURATION//60 if mode == MODE else 0)
        arena = self.endpoint.start_shared(
            [member.account_id for member in cohort], teams, map_id,
            bot_counts=bot_counts, room_mode=mode,
            room_settings=room_settings,
            room_lineup=session.lineup,
            sense_members={member.account_id: member for member in cohort},
            sense_bot_seed=session.id)
        for member in cohort:
            member.in_arena = True
            member.account_ready = False
        session.arena = arena
        session.destination = None
        session.vote_display.clear()
        session.ready_members.clear()
        session.vote_deadline = 0.
        session.show_winner_until = 0.
        if session.room_id is not None:
            room = self.endpoint.rooms.rooms.get(session.room_id)
            if room is not None:
                room.arena_id = arena.result_id
        if mode == MODE:
            session.round += 1
            session.ballot = ()
        self._emit(session, 'arena', arena_id=arena.result_id, map_id=map_id, mode=mode,
                   accounts=[member.account_id for member in cohort])

    async def _join(self, session, arena, addr, client, member):
        try:
            added = await self.endpoint.sense_join_live(arena, addr, client, member)
            if added and session.arena is arena and session.destination is None:
                member.in_arena = True
                member.account_ready = False
                self._emit(session, 'joined', account_id=client.account_id, arena_id=arena.result_id)
        except Exception as exc:
            # The next arena may already be replacing this one.
            if (session.members.get(member.account_id) is member and session.arena is arena
                    and session.destination is None and not arena.finished_at):
                self.endpoint._report_fault('sense_join', exc, account_id=client.account_id,
                                            arena_id=arena.result_id)
                self.endpoint.refuse_sense_join(addr, client)
        finally:
            session.joining = None

    def _advance(self, session, now):
        arena = session.arena
        if session.destination is not None:
            if session.joining is not None:
                return
            old = session.arena
            if session.show_winner_until:
                if now < session.show_winner_until:
                    return
                session.show_winner_until = 0.
                for addr, client in tuple(self.endpoint.clients.items()):
                    if client.arena_id == old.result_id:
                        self.endpoint.return_to_hangar(addr, client, sense_transfer=True)
            if old is not None and now >= session.bridge_deadline:
                # Players still loading the retiring scene cannot acknowledge
                # end-of-round. Their next eligible destination is the lobby.
                for addr, client in tuple(self.endpoint.clients.items()):
                    if client.arena_id == old.result_id and not client.battle_spawned:
                        self.endpoint.return_to_hangar(addr, client, sense_transfer=True)
            cohort = []
            outstanding = []
            for member in session.members.values():
                _, client = self._client(member.account_id)
                if client is None:
                    continue
                if client.phase == 'account' and not client.arena_id and member.account_ready:
                    cohort.append(member)
                else:
                    outstanding.append(member)
            if not cohort or (outstanding and now < session.bridge_deadline):
                return
            if old is not None:
                registry = self.endpoint.arenas
                if registry.get(old.result_id) is old:
                    if any(p.attached for p in old.players.values()):
                        return
                    registry.remove_if_empty(old)
                if not old.closed:
                    return
                if getattr(old, 'owner_backed', False):
                    owners = self.endpoint.owner_service
                    if old.result_id in owners.jobs or owners.settlement_pending(old.result_id):
                        return
            self._open_world(session, cohort)
            self._release_prewarm(session)
            return
        if arena is None or arena.closed or arena.retiring:
            for account_id in tuple(session.members):
                self.remove(account_id)
            return
        if arena.building:
            return
        for account, player in arena.players.items():
            if account in session.members and player.loaded and player.attached and account not in session.ready_members:
                session.ready_members.add(account)
                self._emit(session, 'player_ready', account_id=account, arena_id=arena.result_id, mode=arena.room_mode)
        if arena.room_mode == MODE and arena.finished_at:
            self._end_round(session)
            return
        if arena.room_mode == LOBBY_MODE and arena.started:
            if not session.vote_deadline:
                session.vote_deadline = now + self.lobby_seconds
                self._emit(session, 'ballot', maps=list(session.ballot), seconds=self.lobby_seconds)
            winner = self._announce_votes(session, now, final=now >= session.vote_deadline)
            if winner is not None:
                self._release_prewarm(session)
                if winner not in self.endpoint.map_spec_errors:
                    scheduler = getattr(self.endpoint, 'map_prewarm', None)
                    if scheduler is not None:
                        demand = scheduler.request(self.endpoint.resolve_map_spec(winner))
                        if demand is not None:
                            session.prewarm = (scheduler, demand)
                self._emit(session, 'voted_map', map_id=winner, votes=session.tally())
                session.destination = (MODE, winner)
                session.bridge_deadline = now + ACCOUNT_BRIDGE_GRACE
                session.show_winner_until = now + BALLOT_RESULT_SECONDS
                self._detach_disconnected(session, now)
                return
            self._prepare_candidates(session)
        if arena.finished_at or session.joining is not None:
            return
        for member in session.members.values():
            if member.in_arena or not member.account_ready:
                continue
            addr, client = self._client(member.account_id)
            if client is not None and client.phase == 'account' and not client.arena_id:
                session.joining = asyncio.create_task(self._join(session, arena, addr, client, member))
                return

    def tick(self, now):
        if now < self.next_tick:
            return
        self.next_tick = now + .15
        for session in tuple(self.sessions.values()):
            for member in tuple(session.members.values()):
                if member.disconnected_until and member.disconnected_until <= now:
                    self.remove(member.account_id)
            if not session.members:
                continue
            try:
                self._advance(session, now)
            except Exception as exc:
                self.endpoint._report_fault('sense_session', exc, session_id=session.id)
                # Account clients are already out of the old arena. Stop retrying
                # a bad map at tick rate and release the session reservation.
                if session.destination is not None:
                    for member in tuple(session.members.values()):
                        addr, client = self._client(member.account_id)
                        if client is not None and client.phase == 'account' and client.queue_pending:
                            self.endpoint.cancel_battle_queue(addr, client)
                        self.remove(member.account_id)
