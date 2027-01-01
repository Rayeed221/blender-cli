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


def test_traffic_keeps_left_and_vehicles_do_not_overlap():
    out = {}
    B.traffic(out, np.random.default_rng(1), [shapely.LineString([(0, 0), (2000, 0)])], [14], .4)
    p = np.concatenate([out[f"{k}.p"] for k in ("car", "cng", "bus", "rickshaw")])
    turn = np.concatenate([out[f"{k}.turn"] for k in ("car", "cng", "bus", "rickshaw")])
    assert len(p) > 100 and (np.abs(p[:, 1]) < 7).all()
    east = np.abs(turn) < 1
    assert (p[east, 1] > 0).all() and (p[~east, 1] < 0).all()  # left of an eastbound driver is north
    d = np.abs(p[:, None] - p[None])
    assert not ((d[..., 0] < 2.9) & (d[..., 1] < 1) & ~np.eye(len(p), dtype=bool)).any()


def test_detail_adds_tanks_inside_roofs_and_one_ledge_per_storey_near_a_view():
    out, center = {}, np.array(next(v["center"] for v in B.CFG["views"].values() if "center" in v), float)
    here = [shapely.box(x, center[1], x + 12, center[1] + 12) for x in (center[0], center[0] + 9000)]
    add = lambda key, m, **k: out.update({f"{key}.{a}": b for a, b in m.items()})
    B.detail(add, out, np.random.default_rng(0), np.array(here), np.array([9.6, 9.6]), np.array([0, 0]),
             np.array([center + 6, center + [9006, 6]]), np.array([144, 144.0]), np.array([3, 3]))
    assert set(out["ledge.src"]) == {0} and len(out["ledge.starts"]) == 3 * 5
    assert 9.4 < out["ledge.v"][:, 2].max() < 9.6  # never level with the roof
    assert shapely.contains_xy(shapely.union_all(here), out["tank.p"][:, :2]).all()


def test_unfinished_roads_and_railways_are_left_out():
    busy, open_ = [{"values": ["is_bridge", "is_under_construction"]}], [{"values": ["is_bridge"]}]
    a = {"road_flags": np.array([busy, open_, None, None], dtype=object), "rail_flags": np.array([None, None, busy, None], dtype=object)}
    assert B.in_use(a).tolist() == [False, True, False, True]
