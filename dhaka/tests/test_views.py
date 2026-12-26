import json, math
from pathlib import Path
import numpy as np

VIEWS = json.loads((Path(__file__).parents[1] / "config.json").read_text())["views"]
CENTRES = {"Rampura bridge": (2308, 994), "Malibagh crossing": (1412, -1685), "Khilgaon flyover": (2594, -1496),
           "Mugda hospital": (3012, -3031), "Shapla Chattar, Motijheel": (2140, -3666), "BRAC University": (2511, 1515), "Kamalapur station": (2632, -3074)}


def in_frame(view, x, y):
    """Position in the picture: both values lie within -1..1 when the ground point is visible."""
    a, p = math.radians(view["look"]), math.radians(view["pitch"])
    ahead = np.array([math.sin(a) * math.cos(p), math.cos(a) * math.cos(p), -math.sin(p)])
    right = np.array([math.cos(a), -math.sin(a), 0])
    d = np.array([x, y, 0]) - (np.array([*view["center"], 8]) - ahead * view["distance"])
    half = 18 / view["lens"]
    w, h = view["res"]
    return d @ right / (d @ ahead) / half, d @ np.cross(right, ahead) / (d @ ahead) / (half * h / w)


def test_the_overview_shows_all_five_required_areas():
    for name, at in list(CENTRES.items())[:5]:
        assert max(map(abs, in_frame(VIEWS["east"], *at))) < .97, name


def test_each_close_up_shows_its_own_centre():
    for view, at in zip(("rampura", "malibagh", "khilgaon", "mugda", "motijheel", "bracu", "kamalapur"), CENTRES.values()):
        assert max(map(abs, in_frame(VIEWS[view], *at))) < .97, view
