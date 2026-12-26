import sys
from pathlib import Path

import numpy as np
import shapely

sys.path.insert(0, str(Path(__file__).parent.parent))
import refine as F


def town(photo_shift):
    """Twelve bright roofs on dark ground, and their outlines drawn `photo_shift` metres away from them."""
    res, n = .45, 400
    img = np.full((3, n, n), 60, "u1")
    shapes = []
    rng = np.random.default_rng(1)
    for i in range(4):
        for j in range(3):
            x, y = 30 + 38 * i + rng.uniform(-4, 4), -30 - 48 * j + rng.uniform(-4, 4)
            w, h = rng.uniform(9, 16, 2)
            img[:, int((-y - h) / res):int(-y / res), int(x / res):int((x + w) / res)] = 200
            shapes.append(shapely.box(x, y, x + w, y + h))
    shapes = np.array(shapes)
    return img, res, F.move(shapes, np.tile(-np.array(photo_shift, float), (len(shapes), 1)))


def test_outlines_find_their_roofs():
    img, res, shapes = town((3.6, -2.7))
    d = F.local_moves(shapes, img, res, (0, 0))
    assert np.abs(d - (3.6, -2.7)).max() < .7


def test_road_moves_into_the_gap_and_takes_its_width():
    houses = np.array([shapely.box(0, 3, 60, 15), shapely.box(0, -12, 60, 0)])  # a 3 m gap, centred on y = 1.5
    (line,), (half,) = F.fit_roads([shapely.LineString([(0, -1), (60, -1)])], [5], [3.6], houses)
    assert np.abs(line[3:-3, 1] - 1.5).max() < .3 and .9 < half.max() <= 1.5
    assert shapely.area(shapely.intersection(houses, F.ribbon(line, half))).max() < .5


def test_roads_keep_shared_corners_and_fixed_ends():
    houses = np.array([shapely.box(5, 3, 60, 15), shapely.box(5, -12, 60, 0)])
    a, b = shapely.LineString([(0, 0), (60, 0)]), shapely.LineString([(60, 0), (60, 50)])
    lines, _ = F.fit_roads([a, b], [5, 5], [3.6, 3.6], houses, fixed=[(0, 0)])
    assert np.allclose(lines[0][0], (0, 0)) and np.allclose(lines[0][-1], lines[1][0])


def test_smoothest_path_avoids_the_wall():
    cost = np.zeros((9, 11))
    cost[4, :8] = 50
    path = F.smoothest(cost)
    assert path[4] >= 8 and np.abs(np.diff(path)).max() <= 2


def test_cover_and_green():
    assert np.allclose(F.cover(np.array([shapely.box(0, 0, 2, 2)]), np.array([shapely.box(1, 0, 5, 5)])), .5)
    assert F.is_green((60, 110, 50)) and not F.is_green((150, 148, 140)) and not F.is_green((40, 120, 210))


def test_poles_stand_beside_the_road():
    line, half = [np.column_stack([np.arange(0, 60, 3.0), np.zeros(20)])], [np.full(20, 2.0)]
    houses = np.array([shapely.box(20, 1.5, 40, 9)])
    q, ok = F.beside_roads(np.array([[9, .5], [9.4, .6], [30, 1.0], [50, 30.0], [50, -3.0]]), line, half, houses)
    assert ok.tolist() == [True, False, False, False, True]  # one pole twice, one in a house, one far away
    assert np.allclose(np.abs(q[ok][:, 1]), 2.2, atol=.35)
