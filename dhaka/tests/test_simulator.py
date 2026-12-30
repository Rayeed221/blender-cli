import json, struct, sys
from pathlib import Path
import numpy as np, pytest, shapely
sys.path.insert(0, str(Path(__file__).parents[1]))
import simulator as S

everything = lambda p, s: np.ones(len(p), bool)


def area_up(tri):
    return np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])[:, 2].sum() / 2


@pytest.mark.parametrize("turn, sign", [(1, 1), (-1, -1)])
def test_l_shaped_roof_keeps_area_and_side(turn, sign):
    ring = np.array([[0, 0], [10, 0], [10, 4], [4, 4], [4, 10], [0, 10]])[::turn]
    D = {"r.v": np.column_stack([ring, np.full(6, 5)]), "r.loops": np.arange(6), "r.starts": np.array([0]), "r.src": np.array([7])}
    tri, face, corner = S.triangles(D, "r", everything)
    assert area_up(tri) == pytest.approx(sign * 64) and set(face) == {0}
    assert (D["r.v"][D["r.loops"][corner]] == tri).all()


def test_box_is_closed_and_faces_outwards():
    t = S.boxes((-1, -2, 0), (1, 2, 3), np.array([[5., 5, 1]]), np.array([.7]))
    assert np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6 == pytest.approx(24)


def test_tree_ball_faces_outwards():
    p, f = S.ball(0, np.random.default_rng(0))
    assert len(f) == 80 and (np.linalg.det(p[f]) > 0).all()


def test_start_is_open_ground_near_the_centre():
    wall = S.boxes((-10, -10, 0), (10, 10, 9), np.zeros((1, 3)), np.zeros(1))
    x, y, room = S.start_place(wall, shapely.box(-50, -50, 50, 50), (0, 0))
    assert max(abs(x), abs(y)) > 15 and room > 5 and np.hypot(x, y) < 40


def test_glb_is_y_up_and_well_formed(tmp_path):
    m = S.Mesh()
    m.material("a", colour=(.2, .2, .2))
    m.add("a", np.array([[[0, 0, 5], [1, 0, 5], [0, 1, 5.]]]))
    m.write(tmp_path / "a.glb")
    b = (tmp_path / "a.glb").read_bytes()
    n = struct.unpack("<I", b[12:16])[0]
    doc = json.loads(b[20:20 + n])
    assert struct.unpack("<I", b[8:12])[0] == len(b)
    assert doc["accessors"][0]["min"] == [0, 5, -1] and doc["accessors"][0]["max"] == [1, 5, 0]


def test_facade_tiles_and_stays_a_colour():
    c = S.facade(np.array([.5, .4, .3]), False, np.random.default_rng(0), cell=16)
    assert c.shape == (128, 128, 3) and c.min() >= 0 and c.max() <= 1
