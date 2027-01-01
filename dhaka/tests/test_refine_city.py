import sys
from pathlib import Path

import numpy as np
import shapely

sys.path.insert(0, str(Path(__file__).parent.parent))
import refine as F
import refine_city as C


def test_trees_grow_on_green_free_ground():
    box, free = shapely.box(100, 200, 400, 500), np.ones((300, 300), bool)
    free[:, :100] = False  # built up in the west
    t = C.green_trees(lambda p: np.where(p[:, 1] > 350, .5, .1), box, free)  # green in the north
    assert 600 < len(t) < 1000 and t[:, 0].min() >= 199 and t[:, 1].min() > 349
    few = C.green_trees(lambda p: np.where(p[:, 1] > 350, .5, .1), box, free, np.ones((300, 300), bool))
    assert 0 < len(few) < .15 * len(t)
    assert np.allclose(t[:, 3], C.crown_height(t[:, 2])) and 2.2 <= t[:, 2].min() and t[:, 2].max() <= 4.6


def test_outline_shift_ignores_wrong_pairs():
    rng = np.random.default_rng(2)
    p, s = rng.uniform(0, 600, (200, 2)), rng.uniform(5, 14, (200, 2))
    ours = shapely.box(*p.T, *(p + s).T)
    theirs = F.move(ours, np.tile((2.0, -1.5), (200, 1)))
    assert np.abs(C.outline_shift(theirs, ours) - (-2.0, 1.5)).max() < .3


def test_buildings_need_two_sources_to_appear_or_vanish():
    ours = np.array([shapely.box(0, 0, 10, 10), shapely.box(50, 0, 60, 10), shapely.box(100, 0, 110, 10), shapely.box(150, 0, 160, 10)])
    theirs = np.array([shapely.box(0, 0, 10, 10), shapely.box(0, 50, 10, 60), shapely.box(50, 50, 60, 60), shapely.box(200, 0, 210, 10)])
    present = lambda p, size: ((p[:, 0] < 40) | (p[:, 0] > 195)).astype(float)
    gone, new = C.compare(ours, np.array(["2020", "2020", "2025", "2020"]), theirs, present, lambda p: np.full(len(p), 6.0), np.array([shapely.box(198, -5, 215, 15)]))
    assert gone.tolist() == [False, True, False, True]   # the third was mapped recently
    assert new.tolist() == [False, True, False, False]   # third unseen by the satellite, fourth on a road
    none = C.compare(ours, np.array(["2020"] * 4), theirs, present, lambda p: np.full(len(p), 6.0), theirs[3:], np.array([shapely.LineString([(8, 40), (8, 70)]).buffer(1)]))[1]
    assert not none.any()  # a railway track runs along the second one


def test_decks_trim_lower_or_remove():
    deck = [(np.array([[0, 0, 8.0], [100, 0, 8.0]]), 8), (np.array([[200, 0, 2.0], [300, 0, 2.0]]), 8)]
    g = np.array([shapely.box(10, 3, 20, 20), shapely.box(30, -5, 40, 5), shapely.box(220, -3, 230, 3), shapely.box(50, 3, 60, 20)])
    out, h, note = C.clear_decks(g, np.array([20.0, 20, 6, 4]), deck)
    assert note == {"trimmed": 1, "lowered": 1, "removed": 1}
    assert out[0].bounds[1] == 4.6 and h[1] < 8 - 1.2 and h[2] == 0 and out[3].equals(g[3]) and h[3] == 4


def test_side_road_follows_the_road_it_ends_on():
    houses = np.array([shapely.box(0, 1, 60, 12), shapely.box(0, -14, 28, -4), shapely.box(33, -14, 60, -4)])
    main, side = shapely.LineString([(0, 0), (60, 0)]), shapely.LineString([(30, 0), (30, -40)])
    (a, b), _ = F.fit_roads([main, side], [5, 4], [3.6, 2.4], houses)
    assert shapely.LineString(a).distance(shapely.Point(b[0])) < .01 and b[0][1] < -.5
