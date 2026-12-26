import sys
from pathlib import Path
import numpy as np, pytest, shapely
sys.path.insert(0, str(Path(__file__).parents[1]))
import build_city as B

nan = np.nan


def test_height_tag_beats_floors_and_implausible_tags_are_ignored():
    h, s = B.tagged_heights(np.array([12, nan, 900, 0, nan]), np.array([9, 5, 4, nan, nan]))
    assert h[:3] == pytest.approx([12, 16, 12.8]) and np.isnan(h[3:]).all()
    assert s.tolist() == [0, 1, 1, -1, -1]


def test_gaps_take_the_median_of_neighbours():
    h, s = B.fill_from_neighbours(np.array([6, 8, 10, nan]), np.array([2, 2, 2, -1]), np.array([[0, 0], [1, 0], [2, 0], [1, 1]]))
    assert h[3] == 8 and s.tolist() == [2, 2, 2, 3]


def test_correction_keeps_towers_tall():
    rng = np.random.default_rng(0)
    y = np.r_[rng.uniform(3, 20, 3000), rng.uniform(50, 80, 60)]
    x = np.column_stack([y * .6] * 8)
    fixed = B.fit_correction(x, y)(np.full((1, 8), 70 * .6))
    assert fixed[0] > 55


def test_class_order_is_tag_then_land_use_then_size():
    c = B.classify(["religious", None, None, None, None, None], ["industrial", "industrial", "industrial", None, None, None],
                   np.array([10, 10, 60, 5, 15, 8.0]), np.array([100, 100, 500, 60, 200, 9000.0]))
    assert [B.CLASSES[i] for i in c] == ["religious", "industrial", "tower", "low", "mid", "industrial"]


def test_containing_picks_the_smallest_polygon():
    polys = np.array([shapely.box(4, 4, 6, 6), shapely.box(0, 0, 10, 10)])
    assert B.containing(shapely.points([[5, 5], [1, 1], [20, 20]]), polys).tolist() == [0, 1, -1]


def test_only_the_raised_part_of_a_road_leaves_the_ground_and_tunnels_vanish():
    lines = [shapely.LineString([(0, 0), (100, 0)]), shapely.LineString([(0, 9), (50, 9)])]
    rules = np.array([[{"value": 1, "between": [.4, .6]}], [{"value": -1, "between": None}]], dtype=object)
    up, tier, ui, down, di = B.raised_parts(lines, {"level_rules": rules})
    assert [round(l.length) for l in up] == [20] and tier.tolist() == [1] and ui.tolist() == [0]
    assert [round(l.length) for l in down] == [40, 40] and di.tolist() == [0, 0]
