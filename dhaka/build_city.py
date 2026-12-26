"""Turn data/ into ready-to-load meshes.

  python build_city.py model          heights, classes and blocks for every building (once)
  python build_city.py <crop>         meshes for one crop from config.json -> data/<crop>.npz
"""
import json, sys, time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import rasterio, shapely, shapely.ops
from pyproj import Transformer
from rasterio.features import rasterize
from scipy import ndimage

import geometry as G

HERE = Path(__file__).parent
CFG, DATA = json.loads((HERE / "config.json").read_text()), HERE / "data"
ORIGIN = np.array(CFG["origin"], float)
TO_UTM = Transformer.from_crs(4326, CFG["crs"], always_xy=True)
FLOOR = 3.2
SOURCES = ["height tag", "floor tag", "raster, corrected", "nearby buildings"]
CLASSES = ["low", "mid", "tower", "commercial", "civic", "education", "religious", "industrial", "transit"]
C = {k: i for i, k in enumerate(CLASSES)}
SUBTYPE = {"commercial": "commercial", "entertainment": "commercial", "education": "education", "religious": "religious",
           "industrial": "industrial", "civic": "civic", "medical": "civic", "military": "civic", "transportation": "transit"}
LANDUSE = {"industrial": "industrial", "works": "industrial", "commercial": "commercial", "retail": "commercial",
           "university": "education", "college": "education", "school": "education", "hospital": "civic", "military": "civic",
           "religious": "religious"}
GREEN = {"park", "grass", "garden", "playground", "pitch", "recreation_ground", "cemetery", "grave_yard", "golf_course",
         "fairway", "green", "tee", "meadow", "forest", "village_green", "stadium"}
ROAD_WIDTH = {"motorway": 16, "trunk": 16, "primary": 14, "secondary": 11, "tertiary": 8, "residential": 5,
              "living_street": 4, "unclassified": 5, "service": 4}
MAJOR = {"motorway", "trunk", "primary", "secondary"}


def read(name, columns):
    t = pq.read_table(DATA / f"{name}.parquet", columns=["geometry", *columns])
    g = shapely.from_wkb(t["geometry"].to_numpy(zero_copy_only=False))
    g = shapely.transform(g, lambda a: np.column_stack(TO_UTM.transform(a[:, 0], a[:, 1])) - ORIGIN)
    return g, {c: np.array(t[c].to_pylist(), dtype=object) for c in columns}


def numbers(a):
    return np.array([np.nan if v is None else v for v in a], float)


def in_list(a, options):
    return np.array([v in options for v in a], bool)


# ---------- heights

def tagged_heights(height, floors):
    """Height from tags, and which tag it came from (0 height, 1 floors, -1 none)."""
    ok = lambda a: np.isfinite(a) & (a >= 2.5) & (a <= 200)
    f = floors * FLOOR
    src = np.where(ok(height), 0, np.where(ok(f), 1, -1))
    return np.where(src == 0, height, np.where(src == 1, f, np.nan)), src


def raster_features(geoms):
    with rasterio.open(DATA / "heights.tif") as s:
        h, presence = s.read()
        tr = s.transform
    l, t = tr.c - ORIGIN[0], tr.f - ORIGIN[1]
    local = rasterio.transform.from_origin(l, t, tr.a, tr.a)
    n = len(geoms)
    ids = rasterize(zip(geoms, np.arange(1, n + 1)), out_shape=h.shape, transform=local, dtype="int32")
    inside = (ids > 0) & np.isfinite(h)
    k, v = ids[inside] - 1, h[inside]
    count = np.bincount(k, minlength=n)
    order = np.lexsort((v, k))
    v = v[order]
    start = np.r_[0, np.cumsum(count)[:-1]]
    pick = lambda p: np.where(count > 0, v[np.minimum(start + (p * np.maximum(count - 1, 0)).astype(int), len(v) - 1)], np.nan)
    built = (ids > 0).astype("f4")
    density = ndimage.uniform_filter(built, 51)  # 100 m neighbourhood
    around = ndimage.uniform_filter(np.nan_to_num(h) * built, 51) / np.maximum(density, 1e-3)
    c = shapely.get_coordinates(shapely.centroid(geoms))
    i = ((t - c[:, 1]) / tr.a).astype(int).clip(0, h.shape[0] - 1)
    j = ((c[:, 0] - l) / tr.a).astype(int).clip(0, h.shape[1] - 1)
    area = shapely.area(geoms)
    return np.column_stack([pick(.5), pick(.75), pick(.9), np.bincount(k, presence[inside], minlength=n) / np.maximum(count, 1),
                            np.log(np.maximum(area, 1)), shapely.length(geoms) / np.sqrt(np.maximum(area, 1)),
                            around[i, j], density[i, j]])


def fit_correction(x, y):
    """Average of a learned model (accurate) and a distribution match (keeps towers tall)."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    model = HistGradientBoostingRegressor(loss="absolute_error", max_iter=200, learning_rate=.06, min_samples_leaf=60,
                                          random_state=0).fit(x, y)
    q = np.linspace(0, 1, 200)
    qx, qy = np.quantile(x[:, 1], q), np.quantile(y, q)
    return lambda a: np.clip((model.predict(a) + np.interp(a[:, 1], qx, qy)) / 2, 2.5, 200)


def held_out_error(x, y, block):
    from sklearn.model_selection import GroupKFold
    guess = np.empty(len(y))
    for a, b in GroupKFold(5).split(x, y, block):
        guess[b] = fit_correction(x[a], y[a])(x[b])
    err = lambda e: round(float(np.abs(e - y).mean()), 2)
    return {"tagged_buildings": len(y), "test_blocks_1km": len(np.unique(block)),
            "raw_raster_mean_error_m": err(x[:, 1]), "corrected_mean_error_m": err(guess)}


def fill_from_neighbours(height, src, xy, k=8):
    from scipy.spatial import cKDTree
    gap = ~np.isfinite(height)
    if gap.any():
        near = cKDTree(xy[~gap]).query(xy[gap], k=min(k, int((~gap).sum())))[1].reshape(gap.sum(), -1)
        height = height.copy()
        height[gap], src = np.median(height[~gap][near], 1), np.where(gap, 3, src)
    return height, src


# ---------- classes

def classify(subtype, landuse, height, area):
    """Building tag first, then surrounding land use, then size."""
    size = np.where(height >= 32, C["tower"], np.where(height >= 11, C["mid"], C["low"]))
    size = np.where((area > 2500) & (height < 16), C["industrial"], size)
    tag = lambda a, m: np.array([C[m[v]] if v in m else -1 for v in a])
    a, b = tag(subtype, SUBTYPE), tag(landuse, LANDUSE)
    return np.where(a >= 0, a, np.where((b >= 0) & (height < 32), b, size))


def containing(points, polys):
    """Index of the smallest polygon holding each point, or -1."""
    out = np.full(len(points), -1)
    order = np.argsort(-shapely.area(polys))  # smallest written last
    p, q = shapely.STRtree(points).query(polys[order], predicate="contains") if len(polys) else ([], [])
    rank = np.argsort(p, kind="stable")
    out[np.asarray(q)[rank]] = order[np.asarray(p)[rank]]
    return out


def model():
    t = time.time()
    g, a = read("building", ["height", "num_floors", "subtype"])
    print(f"{len(g)} buildings read, {time.time() - t:.0f}s", flush=True)
    xy, area = shapely.get_coordinates(shapely.centroid(g)), shapely.area(g)
    l, b, r, tp = np.array(CFG["utm_bounds"], float) - np.tile(ORIGIN, 2)
    keep = (area >= 4) & (xy[:, 0] > l) & (xy[:, 0] < r) & (xy[:, 1] > b) & (xy[:, 1] < tp)
    removed = {"smaller_than_4_m2": int((area < 4).sum()), "outside_study_area": int(((area >= 4) & ~keep).sum())}
    row = np.flatnonzero(keep)
    g, xy, area = g[row], xy[row], area[row]
    height, src = tagged_heights(numbers(a["height"][row]), numbers(a["num_floors"][row]))
    x = raster_features(g)
    print(f"raster sampled, {time.time() - t:.0f}s", flush=True)
    seen = np.isfinite(x[:, 0])
    train = seen & (src >= 0)
    block = (xy[train] // 1000) @ [1000, 1]
    accuracy = held_out_error(x[train], height[train], block)
    use = seen & (src < 0)
    height[use], src[use] = fit_correction(x[train], height[train])(x[use]), 2
    height, src = fill_from_neighbours(height, src, xy)
    lu, la = read("land_use", ["class"])
    poly = (shapely.get_type_id(lu) == 3) & in_list(la["class"], LANDUSE)
    inside = containing(shapely.points(xy), lu[poly])
    landuse = np.where(inside >= 0, la["class"][poly][inside], None)
    cls = classify(a["subtype"][row], landuse, height, area)
    np.savez(DATA / "buildings.npz", row=row, height=height.astype("f4"), source=src, cls=cls, xy=xy)
    report = {"buildings": len(row), "removed": removed, "without_height": int((~np.isfinite(height)).sum()),
              "height_source": {n: int((src == i).sum()) for i, n in enumerate(SOURCES)},
              "height_percentiles_m": dict(zip(["5", "50", "95", "99.9"], np.percentile(height, [5, 50, 95, 99.9]).round(1).tolist())),
              "height_check_on_unseen_blocks": accuracy, "class": {n: int((cls == i).sum()) for i, n in enumerate(CLASSES)}}
    assert len(row) + sum(removed.values()) == len(a["height"]) and not report["without_height"]
    (HERE / "model_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2), f"{time.time() - t:.0f}s")


# ---------- layers

def level_of(rules):
    return max((r["value"] or 0 for r in rules), default=0) if rules else 0


def flagged(flags, name):
    return any(name in (f["values"] or []) for f in flags) if flags else False


def crop_box(name):
    c = CFG["crops"][name]
    x, y = np.array(TO_UTM.transform(*c["center_lonlat"])) - ORIGIN
    w, h = c["size"]
    return shapely.box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def raised_parts(lines, attrs):
    """Split each line into raised and ground pieces using the ranges on its level rules."""
    up, tier, idx, down, didx = [], [], [], [], []
    for i, line in enumerate(lines):
        ranges = [(r["between"] or [0, 1], r["value"]) for r in attrs["level_rules"][i] or [] if (r["value"] or 0) > 0]
        if any(r["value"] and r["value"] < 0 for r in attrs["level_rules"][i] or []):
            continue  # tunnels
        cuts = sorted({0.0, 1.0, *(float(c) for r, _ in ranges for c in r)})
        for a, b in zip(cuts, cuts[1:]):
            part = shapely.ops.substring(line, a, b, normalized=True)
            if part.length < .5:
                continue
            lv = max((v for (x, y), v in ranges if x <= a and b <= y), default=0)
            (up if lv else down).append(part)
            (idx if lv else didx).append(i)
            if lv:
                tier.append(lv)
    return up, np.array(tier), np.array(idx, int), down, np.array(didx, int)


def crop(name, seed=7):
    t, rng, box = time.time(), np.random.default_rng(seed), crop_box(name)
    shapely.prepare(box)
    out, near = {}, lambda g: shapely.intersects(box, g)
    add = lambda key, m, **extra: out.update({f"{key}.{k}": v for k, v in {**m, **extra}.items()})

    # water
    w, a = read("water", ["class", "subtype"])
    k = near(w) & ~in_list(a["class"], {"swimming_pool", "wastewater", "sewage", "drain", "ditch"})
    w, wc = w[k], a["class"][k]
    line = shapely.get_type_id(w) == 1
    w = np.where(line, shapely.buffer(w, np.where(wc == "river", 0, 5.0)), w)  # river polygons already exist
    area_ok = shapely.area(w) > 60
    w, wc = shapely.make_valid(w[area_ok]), wc[area_ok]
    river = shapely.intersection(shapely.union_all(w[wc == "river"]), box)
    lake = shapely.difference(shapely.intersection(shapely.union_all(w[wc != "river"]), box), river)
    wet = shapely.union_all([river, lake])
    add("river", G.surface([river], -1.8)), add("lake", G.surface([lake], -1.5))
    land = shapely.difference(box, wet)
    ground = G.surface([land], 0.0)
    banks = G.walls([land], -4.0, 0.0)
    add("ground", G.join([ground, banks]))
    print(f"water {time.time() - t:.0f}s", flush=True)

    # parks
    p, a = read("land_use", ["class"])
    k = near(p) & (shapely.get_type_id(p) >= 3) & in_list(a["class"], GREEN)
    park = shapely.difference(shapely.intersection(shapely.union_all(shapely.make_valid(p[k])), box), wet)
    add("park", G.surface([park], 0.12))

    # roads and rail
    s, a = read("segment", ["class", "subtype", "level_rules", "rail_flags", "names"])
    k = near(s) & (in_list(a["class"], ROAD_WIDTH) | (a["subtype"] == "rail"))
    s, a = s[k], {c: v[k] for c, v in a.items()}
    rail = a["subtype"] == "rail"
    up, tier, ui, down, di = raised_parts(s, a)
    down = np.array(down, dtype=object)
    dc = a["class"][di]
    for key, sel, z in (("street", ~rail[di] & ~in_list(dc, MAJOR | {"tertiary"}), .20), ("road", dc == "tertiary", .28),
                        ("avenue", in_list(dc, MAJOR), .36)):
        half = np.array([ROAD_WIDTH.get(c, 4) / 2 for c in dc[sel]])
        shape = shapely.union_all(shapely.buffer(down[sel], half, quad_segs=3))
        # ponds and lakes are recessed, so ground-level roads over them would float
        add(key, G.surface([shapely.difference(shapely.intersection(shape, box), wet)], z))
    metro = in_list(a["class"][ui], {"subway", "light_rail", "monorail"})
    ends = lambda ls: [p for l in ls for p in (l.coords[0], l.coords[-1])]
    for key, sel, base in (("flyover", ~rail[ui], 7.5), ("metro", metro, 13.0), ("railbridge", rail[ui] & ~metro, 6.0)):
        ls = [up[i] for i in np.flatnonzero(sel)]
        path = G.deck_heights(ls, base * tier[sel] ** .8 if key == "flyover" else np.full(len(ls), base),
                              ends(down[rail[di]] if key != "flyover" else down[~rail[di]]), .03 if key == "railbridge" else .06)
        width = [9.0 if rail[i] else ROAD_WIDTH.get(a["class"][i], 5) for i in ui[sel]]
        deck = G.decks(path, width)
        posts = [(q[0], q[1], q[2]) for pth in path for q in pth[1:-1:3] if q[2] > 3.5]
        if posts:
            q = np.array(posts)
            piers = [G.boxes(q[i:i + 1, :2], 2.0, -4, q[i, 2] - 1.0) for i in range(len(q))]
            deck = G.join([deck, *piers])
        add(key, deck)
    print(f"roads {time.time() - t:.0f}s", flush=True)

    # blocks between main roads give neighbouring buildings a shared colour
    major = [l for l, i in zip([*down, *up], [*di, *ui]) if a["class"][i] in MAJOR | {"tertiary"}]
    cells = shapely.get_parts(shapely.polygonize([shapely.union_all([*major, box.boundary])]))
    cells = cells[shapely.area(cells) > 20000]

    # buildings
    m = np.load(DATA / "buildings.npz")
    inside = shapely.contains_xy(box, m["xy"])
    g = read("building", [])[0][m["row"][inside]]
    h, cls, xy = m["height"][inside].astype(float), m["cls"][inside], m["xy"][inside]
    h = h + rng.uniform(-.4, .4, len(h))  # neighbours with equal floors should not share one flat roof plane
    mesh, roof = G.prisms(g, -3.0, h)
    block = containing(shapely.points(xy), cells)
    add("building", mesh, roof=roof, cls=cls.astype("i4"), height=h.astype("f4"), block=block.astype("i4"),
        xy=xy.astype("f4"), rand=rng.random((len(g), 2)).astype("f4"))
    # stair heads and water tanks on flat roofs
    area = shapely.area(g)
    flat = (h > 8) & (area > 70) & np.isin(cls, [C[c] for c in ("low", "mid", "tower", "commercial", "civic", "education")])
    spot = shapely.get_coordinates(shapely.point_on_surface(g[flat]))
    size = np.clip(np.sqrt(area[flat]) * .3, 2.2, 7)
    caps = G.boxes(spot, size, h[flat], h[flat] + rng.uniform(2.2, 3.4, flat.sum()))
    caps["src"] = np.flatnonzero(flat)[caps["src"]].astype("i4")
    add("roofbox", caps)
    print(f"{len(g)} buildings {time.time() - t:.0f}s", flush=True)

    # trees where the satellite sees vegetation and nothing is built
    x0, y0, x1, y1 = box.bounds
    step = 6.0
    gx, gy = np.meshgrid(np.arange(x0, x1, step), np.arange(y0, y1, step))
    pts = np.column_stack([gx.ravel(), gy.ravel()]) + rng.uniform(-2.8, 2.8, (gx.size, 2))
    with rasterio.open(DATA / "ndvi.tif") as d:
        ndvi, tr = d.read(1), d.transform
    i = ((tr.f - pts[:, 1] - ORIGIN[1]) / 10).astype(int).clip(0, ndvi.shape[0] - 1)
    j = ((pts[:, 0] + ORIGIN[0] - tr.c) / 10).astype(int).clip(0, ndvi.shape[1] - 1)
    v = ndvi[i, j]
    in_park = shapely.contains_xy(park, pts) if not park.is_empty else np.zeros(len(pts), bool)
    chance = np.clip((v - .38) / .35, 0, 1) * np.where(in_park, .6, .45)
    pts = pts[rng.random(len(pts)) < chance]
    res = 2.0
    shape = (int((y1 - y0) / res) + 1, int((x1 - x0) / res) + 1)
    blocked = [(shapely.buffer(q, 1.5), 1) for q in g] + [(wet, 1)] * (not wet.is_empty)
    blocked += [(shapely.buffer(l, ROAD_WIDTH.get(c, 6) / 2 + 1), 1) for l, c in zip(down, dc)]
    mask = rasterize(blocked, out_shape=shape, transform=rasterio.transform.from_origin(x0, y1, res, res), dtype="uint8")
    free = mask[((y1 - pts[:, 1]) / res).astype(int).clip(0, shape[0] - 1), ((pts[:, 0] - x0) / res).astype(int).clip(0, shape[1] - 1)] == 0
    pts = pts[free]
    out["tree.xy"], out["tree.rand"] = pts.astype("f4"), rng.random((len(pts), 2)).astype("f4")
    out["ndvi"], out["ndvi_bounds"] = ndvi.astype("f4"), np.array([tr.c - ORIGIN[0], tr.f - ORIGIN[1] - 10 * ndvi.shape[0],
                                                                   tr.c - ORIGIN[0] + 10 * ndvi.shape[1], tr.f - ORIGIN[1]])
    out["box"] = np.array(box.bounds)
    np.savez(DATA / f"{name}.npz", **out)
    faces = {k[:-7]: len(v) for k, v in out.items() if k.endswith(".starts")}
    print(json.dumps({"crop": name, "buildings": len(g), "trees": len(pts), "blocks": len(cells), "faces": faces}), f"{time.time() - t:.0f}s")


if __name__ == "__main__":
    model() if sys.argv[1] == "model" else crop(sys.argv[1])
