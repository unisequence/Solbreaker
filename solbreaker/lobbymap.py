"""Authored Sense Leakage voting plaza and its server-space coordinates."""
from pathlib import Path

from . import proving_ground_map


MAP_ID = 108
KEY = 'solbreaker_sense_lobby'
DESCRIPTOR = 'private/sense-lobby.json'
BUNDLE = Path(__file__).with_name('assets') / 'sense-lobby.json.gz'
VOTE_CENTERS = ((-24., 35.), (0., 35.), (24., 35.))
VOTE_RADIUS = 8.
MARKER_Y = 5.
BOUNDS = (-56., -48., 56., 57.)
TERRAIN_SIZE = 256
PALETTE = ('#37e7ba', '#58baff', '#cf90ff')
_COLUMNS = (0., -8., 8., -16., 16., -24., 24., -32., 32.)
SPAWNS = tuple((x, z, 0.) for z in (-18., -30.) for x in _COLUMNS)
TEAM_SPAWNS = tuple(tuple((x, z) for x, z, _ in SPAWNS[offset:offset+9])
                    for offset in (0, 9))
_HALF = TERRAIN_SIZE / 2
AUTHORED = proving_ground_map.AuthoredMap(
    KEY, MAP_ID, DESCRIPTOR, TEAM_SPAWNS, public=False, bounds=BOUNDS,
    landscape_bbox=(-_HALF, -_HALF, 0., _HALF, _HALF, 100.),
    texture_prefix=KEY, compact=True, compiler_version=20)


def install(lab, manifest):
    proving_ground_map.install(lab, manifest, bundle=BUNDLE, authored=AUTHORED)
