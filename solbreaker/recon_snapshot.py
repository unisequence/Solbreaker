"""Build recipient-scoped experimental recon snapshots without transport.

The caller supplies a checked roster from the current arena. The v1 wire
format does not include last-known coordinates, source of a marker, or an
expiry; this builder must not pretend to provide those missing facts.
"""
from dataclasses import dataclass, replace
import math

from .recon import ReconState
from .recon_wire import ReconSnapshot, encode
from .roster import LARGE_BATTLE_SIZE, LARGE_TEAM_SIZE, TEAM_SIZE, TEAMS
from .sandbox import vehicle_wire_id


@dataclass(frozen=True)
class RosterVehicle:
    entity_id: int
    team: int
    alive: bool

    def __post_init__(self):
        if type(self.entity_id) is not int or not 1 <= self.entity_id <= 0xffffffff:
            raise ValueError('Invalid roster entity ID')
        if type(self.team) is not int or self.team not in TEAMS:
            raise ValueError('Invalid roster team')
        if type(self.alive) is not bool:
            raise ValueError('Invalid roster alive state')


def build_recon_snapshot(state, roster, observer_id, *, battle_id, sequence, now, large_teams=False):
    """Return a complete wire-v1 snapshot; does not mutate ``state``.

    Roster includes the observer, both allies and enemies, even if dead. It
    must be captured consistently with the state and current simulation time.
    A dead observer receives an empty snapshot with its lamp off.
    """
    if not isinstance(state, ReconState):
        raise ValueError('Invalid recon state')
    capacity = LARGE_BATTLE_SIZE if large_teams else TEAM_SIZE * len(TEAMS)
    team_limit = LARGE_TEAM_SIZE if large_teams else TEAM_SIZE
    if not isinstance(roster, (tuple, list)) or not 1 <= len(roster) <= capacity:
        raise ValueError('Invalid roster')
    if any(not isinstance(vehicle, RosterVehicle) for vehicle in roster):
        raise ValueError('Invalid roster vehicle')
    ids = [vehicle.entity_id for vehicle in roster]
    if len(set(ids)) != len(ids) or any(sum(v.team == team for v in roster) > team_limit for team in TEAMS):
        raise ValueError('Duplicate entity or oversized team')
    if type(observer_id) is not int or observer_id not in ids:
        raise ValueError('Observer not in roster')
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
        raise ValueError('Invalid simulation time')
    observer = roster[ids.index(observer_id)]
    markers = tuple(sorted(vehicle.entity_id for vehicle in roster
        if observer.alive and vehicle.alive and vehicle.team != observer.team and
        state.visible(observer_id, observer.team, vehicle.entity_id, now)))
    lamp = observer.alive and state.alert_active(observer_id, now)
    return ReconSnapshot(battle_id, sequence, lamp, markers)


def build_personal_snapshot(arena, observer_id, *, battle_id, sequence):
    """Count combatants only. Sandbox slots are outside the team limits."""
    from .mad_games import concealed

    observer = arena.vehicles[observer_id]
    phased = getattr(getattr(arena, 'time_stop', None), 'entity', None)
    spectators = getattr(arena, 'observer_entities', ())
    targets = getattr(arena, 'practice_slots', ())
    roster = tuple(RosterVehicle(v.entity_id, v.team, v.alive)
                   for v in arena.vehicles.values()
                   if v.entity_id not in targets and v.entity_id not in spectators
                   and v.entity_id != phased and not concealed(v, observer.team))
    return build_recon_snapshot(arena.recon, roster, observer_id,
                                battle_id=battle_id, sequence=sequence,
                                now=arena.simulation_time, large_teams=getattr(arena, 'large_teams', False))


def uses_team_spotting_snapshots(arena):
    """True when the arena publishes team-scoped enemy visibility snapshots."""
    return bool(getattr(arena, 'team_spotting', False)
                or getattr(arena, 'sense_match', None) is not None)


def build_team_spotting_snapshot(arena, observer_id, *, battle_id, sequence):
    """Send the enemy markers visible to this observer's team."""
    from .mad_games import concealed

    observer = arena.vehicles[observer_id]
    phased = getattr(getattr(arena, 'time_stop', None), 'entity', None)
    targets = tuple(sorted(
        vehicle.entity_id for vehicle in arena.vehicles.values()
        if vehicle.alive and vehicle.entity_id != phased and vehicle.team != observer.team
        and arena._player_attached(vehicle) and not concealed(vehicle, observer.team)
    ))
    lamp = observer.alive and observer.mad_observation_warning
    return ReconSnapshot(battle_id, sequence, lamp, targets)


def encode_arena_recon_snapshot(arena, snapshot, observer_id):
    boss = getattr(arena, 'big_boss', None)
    if boss is not None:
        observer = arena.vehicles[observer_id]
        phase = getattr(getattr(arena, 'time_stop', None), 'entity', None)
        tracked = {entity for entity in boss.bosses if entity != phase
                   and arena.vehicles[entity].account_id is None
                   and arena.vehicles[entity].alive and arena.vehicles[entity].team != observer.team}
        snapshot = replace(snapshot, markers=tuple(sorted(tracked.union(snapshot.markers))))
    # A placed target has a separate lifetime and may have changed its wire
    # ID. Only the proving ground and solo practice reveal it unconditionally.
    practice = getattr(arena, 'practice', False)
    recon = getattr(arena, 'recon', None)
    if practice or (recon is not None and getattr(arena, 'practice_active', None)):
        observer = arena.vehicles[observer_id]
        markers = set(snapshot.markers)
        if observer.alive:
            phase = getattr(getattr(arena, 'time_stop', None), 'entity', None)
            markers.update(entity for entity in arena.practice_active
                           if entity != phase and arena.vehicles[entity].alive
                           and arena.vehicles[entity].team != observer.team
                           and (practice or recon.visible(observer_id, observer.team, entity,
                                                          arena.simulation_time)))
        snapshot = replace(snapshot, markers=tuple(sorted(vehicle_wire_id(arena, entity) for entity in markers)))
    return encode(snapshot)
