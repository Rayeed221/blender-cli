"""Hand-modelled landmarks, placed on their mapped sites. Each returns {material: mesh}.

Sizes marked "estimate" are not published anywhere we could read; README.md lists them.
"""
import numpy as np
import shapely
from shapely import affinity
import geometry as G

SHAPLA = (2140.0, -3666.0)          # mapped fountain, 634 m2
STATION_HALL = ((2631.6, -3074.3), 81.6, 1.1)   # centre, side, rotation: the square hall in the mapped station outline
BRACU = ((2511.0, 1515.0), -2.0)    # roof centre and rotation, from the Sentinel-2 image
BRACU_BASE, BRACU_ROOF, STOREY = 12.6, 50.4, 4.2   # park storeys below nine academic ones; height fits the 60 m shadow


def place(geom, at, turn):
    return affinity.translate(affinity.rotate(geom, turn, origin=(0, 0)), *at)


def grid(p, src=0):
    """Mesh from an (n, m, 3) grid of points."""
    n, m = p.shape[:2]
    i = (np.arange(n - 1)[:, None] * m + np.arange(m - 1)).ravel()
    f = np.stack([i, i + m, i + m + 1, i + 1], 1)
    return dict(v=p.reshape(-1, 3).astype("f4"), loops=f.ravel().astype("i4"), starts=(np.arange(len(f)) * 4).astype("i4"),
                src=np.full(len(f), src, "i4"))


def slab(geom, z0, z1):
    """Closed slab, so it can also be seen from below."""
    under = G.surface([geom], z0)
    under["loops"] = under["loops"].reshape(-1, 3)[:, ::-1].ravel()
    return G.join([G.prisms([geom], z0, z1)[0], under])


def turned(mesh, at, turn):
    a = np.radians(turn)
    r = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
    v = mesh["v"].astype(float).copy()
    v[:, :2] = v[:, :2] @ r + at
    return {**mesh, "v": v.astype("f4")}


def rects(cx, cy, w, d, z0, z1):
    cx, cy, w, d, z0, z1 = np.broadcast_arrays(*[np.asarray(a, float) for a in (cx, cy, w, d, z0, z1)])
    return G.prisms(shapely.box(cx - w / 2, cy - d / 2, cx + w / 2, cy + d / 2), z0, z1)[0] if cx.size else G.join([])


def shapla():
    """White lily standing in its round pool. Flower size is an estimate."""
    def petal(angle, length, width, lean, curl, z):
        t, s = np.linspace(0, 1, 13), np.linspace(-1, 1, 7)
        half = width / 2 * np.sin(np.pi * np.clip(t, .06, .985) ** .8) ** .8
        out = .5 + length * (np.sin(lean) * t + curl * t ** 3)
        up = z + length * np.cos(lean) * t * (1 - .18 * t * abs(curl))
        x = out[:, None] - .35 * half[:, None] * (1 - s ** 2) * -1
        p = np.stack([x, half[:, None] * s, np.broadcast_to(up[:, None], (13, 7))], 2)
        c, q = np.cos(angle), np.sin(angle)
        return np.stack([p[..., 0] * c - p[..., 1] * q, p[..., 0] * q + p[..., 1] * c, p[..., 2]], 2)
    white = [grid(petal(2 * np.pi * (k + o) / n, l, w, a, c, 2.4), k)
             for n, o, l, w, a, c in ((9, 0, 7.2, 3.0, 1.02, -.10), (9, .5, 7.4, 2.8, .68, -.08), (7, .2, 7.2, 2.4, .36, -.04))
             for k in range(n)]
    disc = lambda r, n=48: shapely.Point(0, 0).buffer(r, quad_segs=n // 4)
    pads = [affinity.translate(disc(r, 24), 8.6 * np.cos(a), 8.6 * np.sin(a)) for a, r in zip(np.arange(7) * .9, (1.5, 1.1, 1.7, 1.2, 1.6, 1.0, 1.4))]
    parts = dict(
        lm_white=G.join([*white, slab(disc(13.6).difference(disc(12.9)), 0, 1.25)]),
        lm_yellow=slab(disc(.85, 24), 2.4, 5.2),
        lm_leaf=G.join([slab(disc(.5, 24), 0, 2.5), *[slab(p, .85, 1.0) for p in pads]]),
        lm_pool=G.surface([disc(13.0)], .82))
    return {k: turned(m, SHAPLA, 0) for k, m in parts.items()}


def station(outline, n=6, top=17.98, spring=8.2, steps=12):
    """Kamalapur: 36 pointed concrete shells on 49 columns over the hall, and long roofs over the platforms."""
    at, side, turn = STATION_HALL
    bay = side / n
    u = np.linspace(-1, 1, 2 * steps + 1)
    arch = 1 - np.abs(u) ** 1.45                       # pointed at the crown
    rise = np.maximum(arch[:, None], arch[None, :])    # two crossing vaults; their creases are the diagonal ribs
    shells = []
    for i in range(n):
        for j in range(n):
            c = np.array([(i + .5) * bay, (j + .5) * bay]) - side / 2
            x, y = np.meshgrid(c[0] + u * bay / 2, c[1] + u * bay / 2, indexing="ij")
            shells.append(grid(np.dstack([x, y, spring + (top - spring) * rise]), i * n + j))
    k = (np.arange(n + 1) * bay - side / 2)
    px, py = (a.ravel() for a in np.meshgrid(k, k))
    columns = []
    for z0, z1, w0, w1 in ((0, 5.5, .8, 1.0), (5.5, spring + .9, 1.0, 2.6)):   # columns widen as they rise
        q = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]]) / 2
        for x, y in zip(px, py):
            columns.append(grid(np.stack([np.column_stack([q * w + [x, y], np.full(5, z)]) for w, z in ((w0, z0), (w1, z1))], 1)))
    hall = shapely.box(-side / 2 + 7, -side / 2 + 20, side / 2 - 7, side / 2 - 7)
    square = place(shapely.box(-side / 2, -side / 2, side / 2, side / 2), at, turn)
    out = dict(lm_shell=turned(G.join(shells + columns), at, turn), lm_concrete=turned(slab(hall, 0, 6.2), at, turn))
    glaze = shapely.box(-side / 2 + 6.9, -side / 2 + 19.9, side / 2 - 6.9, side / 2 - 6.9)
    out["lm_glass"] = turned(G.walls([glaze], 1.0, 5.2), at, turn)
    rest = shapely.make_valid(outline).difference(square.buffer(.5))
    long = [p for p in getattr(rest, "geoms", [rest]) if p.area > 60]
    out["lm_platform"] = G.join([slab(p, 5.4, 5.9) for p in long])
    posts = []
    for p in long:
        x0, y0, x1, y1 = p.bounds
        g = np.stack(np.meshgrid(np.arange(x0 + 2, x1, 7), np.arange(y0 + 3, y1, 9)), -1).reshape(-1, 2)
        posts.append(g[shapely.contains_xy(p.buffer(-.6), g[:, 0], g[:, 1])])
    out["lm_concrete"] = G.join([out["lm_concrete"], G.boxes(np.concatenate(posts), .5, 0, 5.4)])
    return out


def bracu_blocks():
    """Five blocks in an L with open breezeways between them, in the building's own axes."""
    w, gap = 26.4, 5.6
    x = -61 + np.arange(4) * (w + gap)
    bars = [shapely.box(a, -35, a + w, 35) for a in x]
    return [*bars, shapely.box(17, -35 - gap - 36, 17 + 41, -35 - gap)]


def bracu(rng):
    """BRAC University, Merul Badda: nine storeys of louvred blocks raised over a park and pond, under a solar roof."""
    at, turn = BRACU
    blocks = bracu_blocks()
    whole = shapely.box(-61, -35, 61.4, 35).union(shapely.box(17, -77, 58, -35))
    field = shapely.box(-41, -11, 13, 13)
    m = {k: [] for k in ("lm_concrete", "lm_glass", "lm_louvre", "lm_pv", "lm_turf", "lm_track", "lm_pool", "lm_white")}
    levels = np.arange(BRACU_BASE, BRACU_ROOF + .1, STOREY)
    plants = []
    for b in blocks:
        inner = b.buffer(-2.0, join_style="mitre")
        for z in levels:
            m["lm_concrete"].append(slab(b, z - .45, z))
        m["lm_glass"].append(G.walls([inner], BRACU_BASE, BRACU_ROOF - .45))
        ring = b.exterior
        s = np.arange(.6, ring.length, 1.2)
        p = shapely.get_coordinates(shapely.line_interpolate_point(ring, s))
        for z in levels[:-1]:
            on = rng.random(len(s) // 9 + 1).repeat(9)[:len(s)] < .72   # louvres come in panels; the rest stays open
            m["lm_louvre"].append(rects(p[on, 0], p[on, 1], .22, .22, z, z + STOREY - .45))
            green = rng.random(len(s) // 6 + 1).repeat(6)[:len(s)] < .42
            q = p[green] + rng.uniform(-.25, .25, (green.sum(), 2))
            plants.append(np.column_stack([q, np.full(len(q), z + .1)]))
    # bridges cross the breezeways at every storey
    for a, b in zip(blocks[:3], blocks[1:4]):
        for y in (-22, 0, 22):
            for z in levels[:-1]:
                m["lm_concrete"].append(slab(shapely.box(a.bounds[2], y - 2, b.bounds[0], y + 2), z - .35, z - .02))
    for z in levels[:-1]:
        m["lm_concrete"].append(slab(shapely.box(32, -40.6, 42, -35), z - .35, z - .02))
    # columns, and the low park buildings between them
    g = np.stack(np.meshgrid(np.arange(-55, 60, 10.6), np.arange(-73, 34, 10.6)), -1).reshape(-1, 2)
    g = g[shapely.contains_xy(whole.buffer(-2), g[:, 0], g[:, 1])]
    m["lm_concrete"].append(G.boxes(g, 1.2, -4, BRACU_BASE))
    for box, z in ((shapely.box(-20, -30, 50, 20), 1.2), (shapely.box(-8, -24, 44, 12), 7.0), (shapely.box(18, -74, 56, -42), 1.2)):
        m["lm_concrete"].append(slab(box, -3, z))
    m["lm_glass"].append(G.walls([shapely.box(-2, -20, 40, 8)], 1.2, 6.8))
    # roof: field, running track, pool, and the solar canopy open above the field
    deck = BRACU_ROOF + .15
    m["lm_concrete"].append(slab(whole.difference(field.buffer(9)), deck - .6, deck))
    m["lm_track"].append(slab(field.buffer(9).intersection(whole), deck - .6, deck + .02))
    m["lm_turf"].append(G.surface([field.buffer(2)], deck + .08))
    m["lm_pool"].append(G.surface([shapely.box(36, -8, 48, 17)], deck + .12))
    m["lm_white"].append(slab(shapely.box(35, -9, 49, 18).difference(shapely.box(36, -8, 48, 17)), deck, deck + .35))
    canopy = whole.buffer(1.5, join_style="mitre").difference(field.buffer(1, join_style="mitre"))
    x0, y0, x1, y1 = canopy.bounds
    c = np.stack(np.meshgrid(np.arange(x0 + 2.1, x1, 4.2), np.arange(y0 + 1.1, y1, 2.2)), -1).reshape(-1, 2)
    panel = shapely.box(c[:, 0] - 2.0, c[:, 1] - .95, c[:, 0] + 2.0, c[:, 1] + .95)
    panel = panel[shapely.covers(canopy, panel)]
    m["lm_pv"].append(G.prisms(panel, BRACU_ROOF + 7.0, BRACU_ROOF + 7.12)[0])
    beams = [shapely.box(x - .15, y0, x + .15, y1) for x in np.arange(x0 + .2, x1, 8.4)]
    m["lm_white"].append(G.join([slab(p, BRACU_ROOF + 6.6, BRACU_ROOF + 6.95) for b in beams
                                 for p in shapely.get_parts(b.intersection(canopy)) if p.area > .2]))
    posts = g[~shapely.contains_xy(field.buffer(3), g[:, 0], g[:, 1])]
    m["lm_white"].append(G.boxes(posts, .4, deck, BRACU_ROOF + 6.6))
    out = {k: turned(G.join(v), at, turn) for k, v in m.items()}
    p = np.concatenate(plants)
    a = np.radians(turn)
    p[:, :2] = p[:, :2] @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]]) + at
    return out, p.astype("f4")


def bracu_site(campus):
    """Pond and planted edge inside the mapped campus boundary."""
    at, turn = BRACU
    pond = place(shapely.box(-66, -37, 58, 47), at, turn).buffer(3).intersection(campus.buffer(-3))
    return pond


def containers(yard, blocked, rng):
    """Stacks of 40-foot boxes standing in blocks, clear of tracks, roads and buildings. The arrangement is invented."""
    x0, y0, x1, y1 = yard.bounds
    x = np.arange(x0 + 4, x1, 2.75)
    x = x[(np.arange(len(x)) % 9) < 6]           # six boxes across, then a lane
    y = np.arange(y0 + 8, y1, 12.9)
    y = y[(np.arange(len(y)) % 6) < 5]
    c = np.stack(np.meshgrid(x, y), -1).reshape(-1, 2)
    foot = shapely.box(c[:, 0] - 1.35, c[:, 1] - 6.3, c[:, 0] + 1.35, c[:, 1] + 6.3)
    ok = shapely.contains(yard.buffer(-3), foot) & ~shapely.intersects(blocked, foot)
    c, foot = c[ok], foot[ok]
    block = np.unique(np.column_stack([(c[:, 0] - x0) // 24.75, (c[:, 1] - y0) // 77.4]), axis=0, return_inverse=True)[1].ravel()
    high = np.clip(np.round(rng.uniform(.3, 3.6, block.max() + 1 if len(block) else 0)[block] + rng.normal(0, .8, len(c))), 0, 4).astype(int)
    k = np.repeat(np.arange(len(c)), high)
    tier = np.concatenate([np.arange(h) for h in high]) if len(k) else np.empty(0)
    return np.column_stack([c[k], .1 + 2.6 * tier]).astype("f4"), foot[high > 0]
