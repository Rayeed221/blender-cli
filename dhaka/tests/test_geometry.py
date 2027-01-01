import sys
from pathlib import Path
import numpy as np, pytest, shapely
sys.path.insert(0, str(Path(__file__).parents[1]))
import geometry as G

SQUARE = shapely.box(0, 0, 10, 10)
COURTYARD = shapely.Polygon([(20, 0), (30, 0), (30, 10), (20, 10)], [[(23, 3), (23, 7), (27, 7), (27, 3)]])


def face_normals_and_areas(m):
    ends = np.r_[m["starts"][1:], len(m["loops"])]
    n = []
    for a, b in zip(m["starts"], ends):
        p = m["v"][m["loops"][a:b]].astype(float)
        n.append(np.cross(p, np.roll(p, -1, 0)).sum(0) / 2)
    return np.array(n)


def volume(m):
    """Signed volume by the divergence theorem, from faces measured above z=0."""
    ends = np.r_[m["starts"][1:], len(m["loops"])]
    total = 0
    for a, b in zip(m["starts"], ends):
        p = m["v"][m["loops"][a:b]].astype(float)
        for i in range(1, len(p) - 1):
            total += np.dot(p[0], np.cross(p[i], p[i + 1])) / 6
    return total


@pytest.mark.parametrize("poly", [SQUARE, shapely.reverse(SQUARE), COURTYARD])
def test_prism_faces_point_outward_and_enclose_the_right_volume(poly):
    m, roof = G.prisms([poly], 0, 5)  # floor lies on z=0, so its missing face adds nothing
    assert volume(m) == pytest.approx(poly.area * 5)
    nz = face_normals_and_areas(m)[roof][:, 2]
    assert (nz > 0).all() and nz.sum() == pytest.approx(poly.area)


def test_prisms_keep_source_index_across_plain_courtyard_and_multipart_shapes():
    multi = shapely.MultiPolygon([shapely.box(50, 0, 51, 1), shapely.box(60, 0, 61, 1)])
    m, roof = G.prisms([COURTYARD, multi, SQUARE], 0, [3, 4, 5])
    ends = np.r_[m["starts"][1:], len(m["loops"])]
    for a, b, s, r in zip(m["starts"], ends, m["src"], roof):
        if r:
            assert m["v"][m["loops"][a:b], 2] == pytest.approx([3, 4, 5][s])


def test_surface_covers_area_facing_up_and_accepts_nothing():
    m = G.surface([COURTYARD], 1.5)
    n = face_normals_and_areas(m)
    assert (n[:, 2] > 0).all() and n[:, 2].sum() == pytest.approx(COURTYARD.area)
    assert len(G.surface([], 0)["starts"]) == 0


def test_deck_climbs_from_ground_and_stays_level_between_segments():
    a, b, c = (shapely.LineString(p) for p in ([(0, 0), (300, 0)], [(300, 0), (600, 0)], [(600, 0), (900, 0)]))
    za, zb, zc = (p[:, 2] for p in G.deck_heights([a, b, c], [8, 8, 8], [(0, 0), (900, 0)]))
    assert za[0] == 0 and zc[-1] == 0
    assert za[-1] == zb[0] and zb[-1] == zc[0]
    assert zb == pytest.approx(8)
    assert (np.diff(za) >= 0).all()


def test_short_bridge_stays_low_and_floating_line_stays_level():
    short = G.deck_heights([shapely.LineString([(0, 0), (30, 0)])], [8], [(0, 0), (30, 0)])[0]
    assert short[:, 2].max() < 1
    assert G.deck_heights([shapely.LineString([(0, 0), (30, 0)])], [8], [])[0][:, 2] == pytest.approx(8)


def test_deck_is_a_closed_outward_box():
    m = G.decks([np.array([[0, 0, 8], [10, 0, 8], [20, 0, 8.0]])], [6], thickness=1)
    assert volume(m) == pytest.approx(20 * 6 * 1, rel=1e-4)


def test_overlapping_decks_never_share_a_surface_height():
    p = np.array([[0, 0, 8], [10, 0, 8.0]])
    m = G.decks([p] * 60, [6] * 60)
    top = np.zeros(60)
    np.maximum.at(top, m["src"], [m["v"][m["loops"][s:s + 4], 2].max() for s in m["starts"]])
    assert np.diff(np.sort(top)).min() > .001 and np.ptp(top) < .35


def test_facade_coordinates_count_whole_bays_and_storeys():
    poly = shapely.Polygon([(0, 0), (9.8, 0), (9.8, 1), (0, 1)])
    w = G.walls([poly], 0, 7.0)  # one metre of parapet above a 6 m roof
    uv = G.facade_uv(w, np.ones(4, bool), np.array([2]), np.array([6.0])).reshape(4, 4, 2)
    assert sorted(uv[:, :, 0].max(1)) == [0, 0, 3, 3]
    assert uv[:, 0, 1] == pytest.approx(0) and uv[:, 2, 1] == pytest.approx(2 * 7 / 6)
