import sys
from argparse import Namespace
from pathlib import Path
import numpy as np, pytest
from PIL import Image
ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "gazebo")]
import pointcloud as P, simulator as S


@pytest.fixture
def city(tmp_path):
    """100 m of ground, the east half road, with one house of 10 x 10 x 20 m at 20, 0."""
    folder = tmp_path / "models/dhaka_test/meshes"
    folder.mkdir(parents=True)
    m = S.Mesh()
    m.material("ground_00", colour=(.2, .2, .2)), m.material("plaster_0", colour=(.5, .5, .5)), m.material("beyond", colour=(.2, .2, .2))
    q, uv = np.array([[-50, -50, 0], [50, -50, 0], [50, 50, 0], [-50, 50, 0.]]), np.array([[0, 1], [1, 1], [1, 0], [0, 0.]])
    two = [[0, 1, 2], [0, 2, 3]]
    m.add("ground_00", q[two], uv[two]), m.add("beyond", (q * 20 - [0, 0, 1])[two])
    m.add("plaster_0", S.boxes((-5, -5, 0), (5, 5, 20), np.array([[20., 0, 0]]), np.zeros(1)))
    m.write(folder / "city.glb")
    kinds = np.full((200, 200), 1, "u1")  # one tile of two by two
    kinds[:100, 50:100] = 2
    Image.fromarray(kinds).save(folder / "ground_kinds.png")
    return P.City(tmp_path)


def test_rays_measure_distance_and_class(city):
    face, d, u, v = city.rays(np.tile([0, 0, 10.], (4, 1)), np.array([[1, 0, 0], [0, 0, -1], [.6, .6, -.52915], [0, 0, 1.]]))
    assert d[:2] == pytest.approx([15, 10], abs=1e-3) and face[3] == -1
    assert city.look(face[:3], u[:3], v[:3])[0].tolist() == [3, 2, 2]
    face, d, u, v = city.rays(np.array([[-20., 0, 5]]), np.array([[0, 0, -1.]]))
    assert city.look(face, u, v)[0].tolist() == [1]


def test_scan_and_pose_give_back_the_city(city):
    a = Namespace(fov=(-45, 15), rows=8, columns=64, reach=60, noise=0)
    rng = np.random.default_rng(0)
    turn, place = P.attitude(np.column_stack([np.arange(9.), np.arange(9.), np.full(9, 10)]), rng)[4], np.array([4, 4, 10.])
    assert turn @ turn.T == pytest.approx(np.eye(3)) and np.linalg.det(turn) == pytest.approx(1)
    assert turn[0, 0] > .5 and turn[1, 0] > .5  # nose along the path, north east
    xyz, bright, label = P.scan(city, place, turn, a, rng)
    world = xyz @ turn.T + place
    assert np.abs(world[(label == 1) | (label == 2), 2]).max() < 1e-3
    assert (world[label == 3, 0] > 14.99).all() and (label == 3).sum() > 5 and bright.max() <= 1


def test_map_lies_on_the_surfaces_without_the_plain(city):
    xyz, label, _ = P.whole_map(city, 4000, np.random.default_rng(0))
    assert np.abs(xyz[:, :2]).max() <= 50 and xyz[:, 2].min() >= -1e-6 and set(label) == {1, 2, 3}


def test_flight_keeps_clear_of_towers():
    top = np.zeros((60, 60))
    top[25:35, 10:50] = 80
    for seed in range(8):
        p = P.flight(top, 2.0, np.zeros(2), 100, 2.5, np.random.default_rng(seed), 10, 40)
        away = np.maximum(np.maximum([20, 50] - p[:, :2], p[:, :2] - [100, 70]), 0)
        assert len(p) == 40 and np.hypot(*away.T).min() >= 3
    assert np.linalg.norm(np.diff(p, axis=0), axis=1).max() <= 2.51


def test_material_names_get_the_right_class():
    names = dict(glass_3=3, glass=5, tyre=5, car_1=5, tank_0=3, leaf_2=4, bark=4, lm_leaf=4, pole=6, ground_01=1, metro=7, coach_0=7, lm_glass=7)
    assert {n: P.class_of(n) for n in names} == names
