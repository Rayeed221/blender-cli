"""Colours and materials of the buildings, shared by the Blender scene and the simulator world."""
import numpy as np

CLASSES = ["low", "mid", "tower", "commercial", "civic", "education", "religious", "industrial", "transit"]
PAINT = ["#e4dccb", "#d9cfba", "#e6dcc4", "#d8c49a", "#dcc88f", "#d2ad8a", "#cfa79a", "#c2b7a3", "#b7b3aa", "#a9aba6",
         "#b9c2a8", "#a9bbc0", "#c98f6c", "#d8d5cd", "#cbbfa6"]


def linear(h):
    c = np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)]) / 255
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def pick(options, size, rng):
    return np.array([linear(c) for c in options])[rng.integers(0, len(options), size)]


def looks(D, key, rng):
    """Wall and roof of every building: colours, then whether it is brick, bare concrete, curtain wall or tin-roofed."""
    cls, height, area, sat = (D[f"{key}.{k}"] for k in ("cls", "height", "area", "sky"))
    n = len(cls)
    wall = pick(PAINT, n, rng) * rng.uniform(.62, .95, (n, 1))
    is_ = lambda *names: np.isin(cls, [CLASSES.index(k) for k in names])
    roll = rng.random(n)
    brick = (roll < np.select([is_("low"), is_("mid"), is_("education")], [.22, .12, .42], .04))
    wall[brick] = pick(["#a4553a", "#96492f", "#b0654a", "#8f4b36"], brick.sum(), rng) * rng.uniform(.75, 1.05, (brick.sum(), 1))
    bare = ~brick & (rng.random(n) < .13)
    wall[bare] = pick(["#9a968e", "#8b877f", "#a8a196"], bare.sum(), rng) * .85
    curtain = ~brick & ~bare & (rng.random(n) < np.select([is_("commercial") & (height > 14), is_("tower")], [.55, .38], 0))
    wall[curtain] = pick(["#2f5a6b", "#27464f", "#35605a", "#3e5566", "#22333d"], curtain.sum(), rng)
    tin = (is_("low") & (height < 6.5) & (rng.random(n) < .55)) | (is_("industrial") & (height < 14) & (rng.random(n) < .7))
    roof = pick(["#a39d92", "#b0a99c", "#918b81", "#bdb5a6", "#857f77", "#a89a88"], n, rng) * rng.uniform(.75, 1.05, (n, 1))
    roof[tin] = pick(["#8f8f8d", "#a7a8a6", "#7d5a45", "#8d5f48", "#6f8291", "#75897c", "#9b9a95", "#6b4b3c"], tin.sum(), rng)
    wide = (area > 700) & (height < 18)  # big roofs are larger than a satellite pixel, so use their real colour
    real = np.where(sat <= .04045, sat / 12.92, ((sat + .055) / 1.055) ** 2.4)
    roof[wide] = np.clip(real[wide] * 1.5, .03, .75)
    return wall, roof, brick, bare, curtain, tin


def all_looks(D, rng):
    """looks() for every building. In the refined model a building keeps the look it had, and a new one gets its own."""
    look = looks(D, "plain" if "photo" in D else "building", rng)
    if "photo" in D:
        known = D["first"] >= 0
        look = [np.where(known if a.ndim == 1 else known[:, None], a[D["first"]], b) for a, b in zip(look, looks(D, "building", rng))]
    return look
