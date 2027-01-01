import sys
from pathlib import Path
import numpy as np, pytest
from scipy import ndimage
sys.path.insert(0, str(Path(__file__).parents[1]))
import film


def test_flight_is_straight_level_and_steady():
    p = np.array([film.drone_at(i) for i in range(1, film.F["frames"] + 1)])
    step = np.diff(p, axis=0)
    assert np.allclose(step, step[0], atol=1e-9) and step[0, 2] == 0
    assert np.linalg.norm(step[0]) == pytest.approx(film.F["speed"] / film.F["fps"])


@pytest.mark.parametrize("x, y", [(0, 0), (.3, -.2), (-1.4, 1.1)])
def test_shift_finds_small_moves(x, y):
    a = ndimage.gaussian_filter(np.random.default_rng(0).random((120, 160)) * 255, 3) * 8
    assert film.shift(a, ndimage.shift(a, (y, x), order=3, mode="nearest")) == pytest.approx([x, y], abs=.03)
