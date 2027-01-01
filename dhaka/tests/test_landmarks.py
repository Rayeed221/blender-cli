import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
import numpy as np
import shapely
import geometry as G
import landmarks as L


def test_station_has_36_shells_reaching_the_published_height():
    m = L.station(shapely.box(2590, -3300, 2700, -3033))
    v = m["lm_shell"]["v"]
    assert abs(v[:, 2].max() - 17.98) < .01
    at, side, turn = L.STATION_HALL
    local = (v[:, :2] - at)
    r = np.radians(-turn)
    local = local @ np.array([[np.cos(r), np.sin(r)], [-np.sin(r), np.cos(r)]])
    crown = local[v[:, 2] > 17.97]
    cells = np.unique(np.floor((crown + side / 2) / (side / 6) - 1e-3), axis=0)
    assert len({tuple(c) for c in cells if (c >= 0).all() and (c < 6).all()}) == 36


def test_shells_meet_at_the_columns_and_are_low_there():
    v = L.station(shapely.box(2590, -3300, 2700, -3033))["lm_shell"]["v"]
    assert abs(v[:36 * 625, 2].min() - 8.2) < .01


def test_bracu_height_matches_its_shadow_and_stays_near_the_campus():
    m, plants = L.bracu(np.random.default_rng(0))
    top = max(x["v"][:, 2].max() for x in m.values() if len(x["v"]))
    assert 52 < top < 60
    v = np.concatenate([x["v"] for x in m.values()])
    assert np.abs(v[:, :2] - L.BRACU[0]).max() < 85 and len(plants) > 500


def test_bracu_blocks_leave_open_breezeways():
    b = L.bracu_blocks()
    assert len(b) == 5
    assert all(b[i].distance(b[j]) > 5 for i in range(5) for j in range(i))


def test_solar_roof_is_open_above_the_field():
    m, _ = L.bracu(np.random.default_rng(0))
    v = m["lm_pv"]["v"][:, :2] - L.BRACU[0]
    assert len(m["lm_pv"]["starts"]) > 1000 and np.hypot(*(v - [-14, 1]).T).min() > 10


def test_containers_keep_clear_of_tracks_and_stay_in_the_yard():
    yard, track = shapely.box(0, 0, 300, 300), shapely.LineString([(150, 0), (150, 300)]).buffer(3)
    p, foot = L.containers(yard, track, np.random.default_rng(1))
    assert len(p) > 200 and not shapely.intersects(track, foot).any() and shapely.contains(yard, foot).all()
    assert p[:, 2].max() < 4 * 2.6


def test_lily_stands_inside_its_pool():
    v = L.shapla()["lm_white"]["v"]
    r = np.hypot(*(v[:, :2] - L.SHAPLA).T)
    assert r.max() < 14.2 and 6 < v[:, 2].max() < 12
