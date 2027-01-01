"""Turn data/ into ready-to-load meshes.

  python build_city.py model          heights, classes and blocks for every building (once)
  python build_city.py <crop>         meshes for one crop from config.json -> data/<crop>.npz
  python build_city.py east refined   the same with the corrections from refine.py and refine_city.py -> data/east_refined.npz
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
import landmarks as L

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


def in_use(attrs):
    """False for roads and railways the source marks as still being built."""
    return ~np.array([flagged(r, "is_under_construction") or flagged(l, "is_under_construction")
                      for r, l in zip(attrs["road_flags"], attrs["rail_flags"])], bool)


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


def with_roofs(walls, prism, is_roof):
    """Parapet walls joined with the roof faces of plain prisms."""
    ends = np.r_[prism["starts"][1:], len(prism["loops"])]
    first = np.flatnonzero(is_roof)[0]  # prisms() puts every roof after every wall
    cut = prism["starts"][first]
    roof = dict(v=prism["v"], loops=prism["loops"][cut:], starts=prism["starts"][first:] - cut, src=prism["src"][first:])
    return G.join([walls, roof]), np.r_[np.zeros(len(walls["starts"]), bool), np.ones(len(ends) - first, bool)]


def true_colour_at(xy):
    with rasterio.open(DATA / "truecolour.tif") as d:
        rgb, tr = d.read(), d.transform
    i = ((tr.f - xy[:, 1] - ORIGIN[1]) / 10).astype(int).clip(0, rgb.shape[1] - 1)
    j = ((xy[:, 0] + ORIGIN[0] - tr.c) / 10).astype(int).clip(0, rgb.shape[2] - 1)
    return rgb[:, i, j].T


def detail(add, out, rng, g, h, cls, xy, area, floors, reach=1100, seen=False):
    """Stair heads, water tanks and, near the named views, a projecting slab at every storey."""
    flat = np.flatnonzero((h > 5.5) & (area > 45) & (cls != C["industrial"]) & (cls != C["transit"]) & ~np.broadcast_to(seen, len(h)))
    spot = shapely.get_coordinates(shapely.point_on_surface(g[flat]))
    size = np.clip(np.sqrt(area[flat]) * .28, 2.0, 6)
    big = area[flat] > 75
    caps = G.boxes(spot[big], size[big], h[flat][big], h[flat][big] + rng.uniform(2.2, 2.9, big.sum()))
    caps["src"] = flat[big][caps["src"]].astype("i4")
    add("roofbox", caps)
    room = np.sqrt(area[flat])
    def on_roofs(rounds, chance):
        p, z = [], []
        for _ in range(rounds):
            sel = rng.random(len(flat)) < chance
            q = spot[sel] + rng.uniform(-.42, .42, (sel.sum(), 2)) * room[sel, None]
            ok = shapely.contains_xy(shapely.buffer(g[flat][sel], -.7), q[:, 0], q[:, 1])
            p.append(q[ok]), z.append(h[flat][sel][ok])
        return np.column_stack([np.concatenate(p), np.concatenate(z)]).astype("f4")
    green = rng.random(len(flat)) < .28  # rooftop gardens
    out["tank.p"] = on_roofs(6, np.clip(room / 60, .12, .6))
    out["plant.p"] = on_roofs(14, np.where(green, .75, .03))
    for k in ("tank", "plant"):
        out[f"{k}.r"] = rng.random((len(out[f"{k}.p"]), 2)).astype("f4")
    close = np.zeros(len(g), bool)
    for v in CFG["views"].values():
        if "center" in v:
            close |= np.hypot(*(xy - v["center"]).T) < reach
    near = np.flatnonzero(close & (floors >= 2) & (cls != C["industrial"]) & (area > 30))
    rings = shapely.buffer(g[near], .42, join_style="mitre", mitre_limit=2)
    n = floors[near].astype(int)
    who = np.repeat(np.arange(len(near)), n)
    level = np.concatenate([np.arange(1, k + 1) for k in n]) if len(n) else np.empty(0)
    top = level * (h[near] / n)[who] - .06  # just below the roof: two faces at one height render black
    slab = G.prisms(rings[who], top - .16, top)[0] if len(who) else G.join([])
    slab["src"] = near[who[slab["src"]]].astype("i4")
    add("ledge", slab)


def along(lines, spacing, rng):
    """Random points on lines: position, heading and source line."""
    p, d, k = [], [], []
    for i, l in enumerate(lines):
        c = np.asarray(l.coords if hasattr(l, "coords") else l, float)
        seg = np.hypot(*np.diff(c[:, :2], axis=0).T)
        run = np.r_[0, np.cumsum(seg)]
        n = rng.poisson(run[-1] / spacing)
        if not n or run[-1] < 8:
            continue
        s = rng.uniform(3, run[-1] - 3, n)
        j = np.clip(np.searchsorted(run, s) - 1, 0, len(seg) - 1)
        t = ((s - run[j]) / np.maximum(seg[j], 1e-6))[:, None]
        q = c[j] * (1 - t) + c[j + 1] * t
        p.append(np.column_stack([q, np.zeros(n)])[:, :3]), k.append(np.full(n, i))
        d.append((c[j + 1] - c[j])[:, :2] / np.maximum(seg[j], 1e-6)[:, None])
    return (np.concatenate(p), np.concatenate(d), np.concatenate(k)) if p else (np.empty((0, 3)), np.empty((0, 2)), np.empty(0, int))


def traffic(out, rng, lines, width, z):
    """Vehicles in lanes, keeping left as in Bangladesh, without overlaps."""
    from scipy.spatial import cKDTree
    p, d, k = along(lines, 6.5, rng)
    w = np.asarray(width, float)[k]
    lanes = np.maximum((w / 2 // 2.9).astype(int), 1)
    lane = (rng.random(len(p)) * lanes).astype(int)
    way = np.where(rng.random(len(p)) < .5, 1, -1)
    left = np.column_stack([-d[:, 1], d[:, 0]]) * way[:, None]
    p[:, :2] += left * ((lane + .5) * (w / 2 / lanes))[:, None]
    p[:, 2] += z
    kind = rng.choice(4, len(p), p=[.42, .24, .10, .24])  # car, auto-rickshaw, bus, rickshaw
    kind = np.where((kind == 2) & (w < 8), 3, kind)
    kind = np.where((kind < 2) & (w < 3.4), 3, kind)  # no cars where they do not fit
    gap = np.array([5.2, 3.6, 11.5, 3.0])[kind]
    keep = w >= 2
    if len(p):
        for i, j in cKDTree(p).query_pairs(11.5, output_type="ndarray"):
            if keep[i] and keep[j]:
                e = p[i, :2] - p[j, :2]
                ahead, aside = abs(e @ d[i]), abs(e[0] * d[i, 1] - e[1] * d[i, 0])
                if ahead < (gap[i] + gap[j]) / 2 and aside < 2.2 and abs(p[i, 2] - p[j, 2]) < 3:
                    keep[j] = False
    h = np.arctan2(d[:, 1] * way, d[:, 0] * way)
    for i, name in enumerate(("car", "cng", "bus", "rickshaw")):
        s = keep & (kind == i)
        out[f"{name}.p"], out[f"{name}.turn"] = p[s].astype("f4"), h[s].astype("f4")


def trains(out, rng, track, coach=20.5):
    """Standing rakes of coaches on some of the longer tracks."""
    p, turn = [], []
    for l in track:
        n = min(int((l.length - 30) // coach), int(rng.integers(6, 13)))
        if n < 4 or rng.random() > .45:
            continue
        s = rng.uniform(15, l.length - 15 - n * coach) + coach * np.arange(n + 1)
        q = shapely.get_coordinates(shapely.line_interpolate_point(l, s))
        p.append((q[1:] + q[:-1]) / 2), turn.append(np.arctan2(*(q[1:] - q[:-1]).T[::-1]))
    p = np.concatenate(p) if p else np.empty((0, 2))
    out["coach.p"] = np.column_stack([p, np.full(len(p), .42)]).astype("f4")
    out["coach.turn"] = (np.concatenate(turn) if turn else np.empty(0)).astype("f4")


def landmark_sites(box):
    """Mapped outlines that the landmark models stand on, or None outside this crop."""
    if not shapely.contains(box, shapely.Point(L.SHAPLA)):
        return None
    lu = read("land_use", [])[0]
    pick = lambda p, lo, hi: next(g for g in lu[shapely.contains(lu, shapely.Point(p))] if lo < g.area < hi)
    b = read("building", [])[0]
    hall = b[shapely.contains(b, shapely.Point(L.STATION_HALL[0]))]
    return dict(campus=shapely.make_valid(pick((2511, 1515), 1.5e4, 2.5e4)), yard=shapely.make_valid(pick((2790, -3400), 1.2e5, 2e5)),
                station=max(hall, key=shapely.area))


def landmarks(add, out, rng, sites, blocked):
    """Add the hand-modelled landmarks. Returns the ground they cover."""
    campus, plants = L.bracu(rng)
    parts = {}
    for made in (L.shapla(), L.station(sites["station"]), campus):
        for k, m in made.items():
            parts.setdefault(k, []).append(m)
    for k, m in parts.items():
        add(k, G.join(m))
    out["facade.p"], out["facade.r"] = plants, rng.random((len(plants), 2)).astype("f4")
    p, foot = L.containers(sites["yard"], blocked, rng)
    out["container.p"], out["container.turn"] = p, np.full(len(p), np.pi / 2, "f4")
    towers = [L.place(b, *L.BRACU) for b in L.bracu_blocks()]
    return [*towers, sites["station"], shapely.Point(L.SHAPLA).buffer(15), *foot]


def crop(name, refined=False, seed=7):
    if refined:
        import refine as F, refine_city as F2
        photo, spot = np.load(DATA / "refine_photo.npy"), F.square()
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
    sites = landmark_sites(box)
    river = shapely.intersection(shapely.union_all(w[wc == "river"]), box)
    pond = [L.bracu_site(sites["campus"])] if sites else []
    lake = shapely.difference(shapely.intersection(shapely.union_all([*w[wc != "river"], *pond]), box), river)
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
    park = shapely.difference(shapely.intersection(shapely.union_all([*shapely.make_valid(p[k]), *([sites["campus"]] if sites else [])]), box), wet)
    add("park", G.surface([park], 0.12))

    # roads and rail
    s, a = read("segment", ["class", "subtype", "level_rules", "road_flags", "rail_flags"])
    k = near(s) & in_use(a) & (in_list(a["class"], ROAD_WIDTH) | (a["subtype"] == "rail"))
    s, a = s[k], {c: v[k] for c, v in a.items()}
    rail = a["subtype"] == "rail"
    up, tier, ui, down, di = raised_parts(s, a)
    down = np.array(down, dtype=object)
    dc = a["class"][di]
    lane = np.array([ROAD_WIDTH.get(c, 4) for c in dc], float)  # width for traffic and markings
    fitted, surface = np.zeros(len(down), bool), None
    if refined:
        fix = np.load(DATA / "refine_city.npz", allow_pickle=True)
        b = np.load(DATA / "buildings.npz")
        houses = shapely.intersects(shapely.box(*shapely.buffer(box, 50).bounds), shapely.points(b["xy"]))
        houses[fix["index"]] = False  # their corrected shapes follow
        houses = np.r_[read("building", [])[0][b["row"][houses]], shapely.from_wkb(fix["shape"])[~fix["gone"]], shapely.from_wkb(fix["added"])]
        fitted = ~rail[di]
        fixed = [q for l in up for q in (l.coords[0], l.coords[-1])]
        paths, half = F.fit_roads(down[fitted], lane[fitted], [F.NARROW.get(c, ROAD_WIDTH[c]) for c in dc[fitted]], houses, fixed)
        surface = np.empty(len(down), object)
        surface[np.flatnonzero(fitted)] = F.spread(lambda k: shapely.simplify(F.ribbon(paths[k], half[k]), .08), len(paths))
        down = down.copy()
        down[np.flatnonzero(fitted)] = [shapely.linestrings(p_) for p_ in paths]
        lane[fitted] = [2 * np.percentile(h_, 25) for h_ in half]
    for key, sel, z in (("street", ~rail[di] & ~in_list(dc, MAJOR | {"tertiary"}), .20), ("road", dc == "tertiary", .28),
                        ("avenue", in_list(dc, MAJOR), .36)):
        pieces = shapely.buffer(down[sel], np.array([ROAD_WIDTH.get(c, 4) / 2 for c in dc[sel]]), quad_segs=3)
        if refined:
            pieces = np.where(fitted[sel], surface[sel], pieces)
        shape = shapely.union_all(pieces)
        # ponds and lakes are recessed, so ground-level roads over them would float
        add(key, G.surface([shapely.difference(shapely.intersection(shape, box), wet)], z))
    track = down[rail[di] & ~in_list(dc, {"subway"})]
    add("ballast", G.surface([shapely.difference(shapely.intersection(shapely.union_all(shapely.buffer(track, 2.1)), box), wet)], .16))
    rails = [shapely.offset_curve(l, o) for l in track for o in (-.8, .8)]
    add("rails", G.prisms([shapely.intersection(shapely.buffer(r, .09, cap_style="flat"), box) for r in rails], .16, .42)[0])
    trains(out, rng, track)
    main = in_list(dc, MAJOR)
    kerb = shapely.union_all(shapely.buffer(down[main], [ROAD_WIDTH[c] / 2 + 2.2 for c in dc[main]], quad_segs=3))
    if refined:  # footpaths stop at the house walls
        shapely.prepare(kerb)
        kerb = shapely.difference(kerb, shapely.union_all(houses[shapely.intersects(kerb, houses)]))
    add("pavement", G.surface([shapely.difference(shapely.intersection(kerb, box), wet)], .24))
    dashes = []
    for l in down[main]:
        s0 = np.arange(4, l.length - 4, 9.0)
        if len(s0):
            a0, b0 = (shapely.get_coordinates(shapely.line_interpolate_point(l, s0 + o)) for o in (0, 3))
            dashes.append(np.stack([a0, b0], 1))
    if dashes:
        dash = shapely.buffer(shapely.linestrings(np.concatenate(dashes)), .11, cap_style="flat")
        add("marking", G.surface(dash[shapely.within(dash, box)], .40))
    else:
        add("marking", G.join([]))
    spans = []  # every raised deck: its path and width
    metro = in_list(a["class"][ui], {"subway", "light_rail", "monorail"})
    ends = lambda ls: [p for l in ls for p in (l.coords[0], l.coords[-1])]
    for key, sel, base in (("flyover", ~rail[ui], 7.5), ("metro", metro, 13.0), ("railbridge", rail[ui] & ~metro, 6.0)):
        ls = [up[i] for i in np.flatnonzero(sel)]
        path = G.deck_heights(ls, base * tier[sel] ** .8 if key == "flyover" else np.full(len(ls), base),
                              ends(down[rail[di]] if key != "flyover" else down[~rail[di]]), .03 if key == "railbridge" else .06)
        if key == "flyover":
            decked = path
        width = [9.0 if rail[i] else ROAD_WIDTH.get(a["class"][i], 5) for i in ui[sel]]
        spans += [*zip(path, width)]
        deck = G.decks(path, width)
        posts = [(q[0], q[1], q[2]) for pth in path for q in pth[1:-1:3] if q[2] > 3.5]
        if posts:
            q = np.array(posts)
            piers = [G.boxes(q[i:i + 1, :2], 2.0, -4, q[i, 2] - 1.0) for i in range(len(q))]
            deck = G.join([deck, *piers])
        add(key, deck)
    wide = in_list(dc, MAJOR | {"tertiary", "residential", "unclassified"})
    traffic(out, rng, [*down[wide], *decked], [*lane[wide], *[ROAD_WIDTH.get(a["class"][i], 5) for i in ui[~rail[ui]]]],
            .38)
    print(f"roads {time.time() - t:.0f}s", flush=True)

    # buildings
    m = np.load(DATA / "buildings.npz")
    inside = shapely.contains_xy(box, m["xy"])
    g = read("building", [])[0][m["row"][inside]]
    if sites:  # the campus and the station are replaced by their models
        old = shapely.contains_xy(sites["campus"], m["xy"][inside]) | shapely.equals(g, sites["station"])
        inside[np.flatnonzero(inside)[old]] = False
        g = g[~old]
    h, cls, xy = m["height"][inside].astype(float), m["cls"][inside], m["xy"][inside]
    seen, first = np.zeros(len(g), bool), np.arange(len(g))  # roofs taken from the photo; place in the uncorrected list
    if refined:
        slot = np.full(len(inside), -1)
        slot[np.flatnonzero(inside)] = np.arange(len(g))
        at, here = slot[fix["index"]], slot[fix["index"]] >= 0
        g = g.copy()
        g[at[here]] = shapely.from_wkb(fix["shape"])[here]
        seen[at[here]] = fix["inside"][here]
        keep = np.ones(len(g), bool)
        keep[at[here & fix["gone"]]] = False
        new = shapely.from_wkb(fix["added"])
        g, h, seen = np.r_[g[keep], new], np.r_[h[keep], fix["added_height"]], np.r_[seen[keep], fix["added_seen"]]
        cls = np.r_[cls[keep], np.where(fix["added_height"] >= 11, C["mid"], C["low"])]
        xy, first = np.r_[xy[keep], shapely.get_coordinates(shapely.centroid(new))], np.r_[first[keep], np.full(len(new), -1)]
        g, h, note = F2.clear_decks(g, h, spans)
        keep = h > 0
        g, h, seen, cls, xy, first = g[keep], h[keep], seen[keep], cls[keep], xy[keep], first[keep]
        with np.load(DATA / f"{name}.npz") as plain:  # each building keeps the look it has in the uncorrected model
            out.update({f"plain.{k}": plain[f"building.{k}"] for k in ("cls", "height", "area", "sky")}, first=first)
        print("under flyovers, metro and rail bridges:", note, flush=True)
    h = np.maximum(h + rng.uniform(-.4, .4, len(h)), 2.6)  # neighbours should not share one flat roof plane
    area = shapely.area(g)
    floors = np.maximum(np.round(h / FLOOR), 1)
    parapet = np.where((h > 5.5) & (cls != C["industrial"]), .9, 0)
    walls, roofs = G.walls(g, -3.0, h + parapet), G.prisms(g, -3.0, h)
    mesh, roof = with_roofs(walls, *roofs)
    uv = G.facade_uv(mesh, ~roof, floors, h)
    add("building", mesh, roof=roof, uv=uv, area=area.astype("f4"), sky=true_colour_at(xy).astype("f4"), cls=cls.astype("i4"), height=h.astype("f4"),
        xy=xy.astype("f4"), rand=rng.random((len(g), 2)).astype("f4"), seen=seen.astype("i4"))
    detail(add, out, rng, g, h, cls, xy, area, floors, seen=seen)
    covered = []
    if sites:
        yard = sites["yard"]
        close = shapely.intersects(yard, g)
        lanes = shapely.union_all(shapely.buffer(down, np.where(rail[di], 3.2, [ROAD_WIDTH.get(c, 4) / 2 + .8 for c in dc])))
        raised = shapely.union_all([shapely.buffer(l, 8) for l in up])
        covered = landmarks(add, out, rng, sites, shapely.union_all([lanes, raised, *shapely.buffer(g[close], 2)]))
        add("lm_yard", G.surface([shapely.difference(yard, wet)], .14))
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
    chance = np.clip((v - .24) / .30, 0, 1) * np.where(in_park, .75, .7)
    pts = pts[rng.random(len(pts)) < chance]
    res = 2.0
    shape = (int((y1 - y0) / res) + 1, int((x1 - x0) / res) + 1)
    blocked = [(shapely.buffer(q, 1.5), 1) for q in g] + [(wet, 1)] * (not wet.is_empty)
    blocked += [(shapely.buffer(q, 1.5), 1) for q in covered]
    blocked += [(shapely.buffer(l, ROAD_WIDTH.get(c, 6) / 2 + 1), 1) for l, c in zip(down, dc)]
    mask = rasterize(blocked, out_shape=shape, transform=rasterio.transform.from_origin(x0, y1, res, res), dtype="uint8")
    free = mask[((y1 - pts[:, 1]) / res).astype(int).clip(0, shape[0] - 1), ((pts[:, 0] - x0) / res).astype(int).clip(0, shape[1] - 1)] == 0
    pts = pts[free]
    if refined:
        surfaces = surface[fitted]
        sports, use = read("land_use", ["class"])  # their grass is as green as trees
        sports = sports[near(sports) & (shapely.get_type_id(sports) >= 3) & in_list(use["class"], {"pitch", "stadium", "playground", "track"})]
        solid = [*((q, 1) for q in g), *((q, 1) for q in surfaces), *((q, 1) for q in shapely.buffer(track, 5)), *((q, 1) for q in sports),
                 *((shapely.linestrings(np.asarray(p_)[:, :2]).buffer(w_ / 2 + 2.5), 1) for p_, w_ in spans), *([(wet, 1)] * (not wet.is_empty)), *((q, 1) for q in covered)]
        free = rasterize(solid, out_shape=(int(y1 - y0), int(x1 - x0)), transform=rasterio.transform.from_origin(x0, y1, 1, 1), dtype="uint8") == 0
        green = lambda p: ndimage.map_coordinates(ndvi, [(tr.f - p[:, 1] - ORIGIN[1]) / 10 - .5, (p[:, 0] + ORIGIN[0] - tr.c) / 10 - .5], order=1, mode="nearest")
        cover, kind = read("land_cover", ["subtype"])
        woods = [(q, 0) for q in cover[near(cover) & (kind["subtype"] == "forest")]] + [(park, 0)] * (not park.is_empty)
        lots = [(q, 0) for q in shapely.buffer(g, 40, quad_segs=2)]
        fields = rasterize([*lots, *woods], out_shape=free.shape, transform=rasterio.transform.from_origin(x0, y1, 1, 1), fill=1, dtype="uint8") > 0
        mapped = F2.green_trees(green, box, free, fields)
        mapped = mapped[~shapely.contains_xy(spot, mapped[:, :2])]
        pts = pts[:0]
        crowns = F.find_trees(photo, [*g[seen], *([wet] if not wet.is_empty else []), *surfaces[shapely.intersects(spot, surfaces)]])
        crowns = crowns[shapely.contains_xy(spot, crowns[:, :2])]
        crowns = np.r_[np.column_stack([crowns, F2.crown_height(crowns[:, 2])]), mapped]
        out["crown"] = crowns.astype("f4")
        plants, on = F.roof_plants(photo, g[seen])
        room = h[seen][on] > 5.5
        out["plant.p"] = np.r_[out["plant.p"], np.column_stack([plants, h[seen][on]])[room]].astype("f4")
        out["plant.r"] = rng.random((len(out["plant.p"]), 2)).astype("f4")
        objects = np.load(DATA / "refine_poles.npz")
        thing = np.select([np.char.find(objects["kind"], w) >= 0 for w in ("street-light", "support--")], [1, 0], -1)
        q, ok = F.beside_roads(objects["xy"][thing >= 0], paths, half, g)
        out["pole.xy"], out["pole.lamp"] = q[ok].astype("f4"), (thing[thing >= 0][ok] == 1)
        small = photo.transpose(1, 2, 0)
        out["photo"], out["photo_bounds"] = small, np.array(F.square(F.MARGIN).bounds)
        out["photo_area"] = np.array(spot.bounds)
        hit = F2.overlap(g, surfaces) > 2  # square metres of road inside each building
        out["check.xy"], out["check.hit"] = xy.astype("f4"), hit
        print(f"refined: {len(crowns)} trees, {len(plants)} roof plants, {ok.sum()} poles and lamps, roads run into {hit.sum()} of {len(g)} buildings", flush=True)
    out["tree.xy"], out["tree.rand"] = pts.astype("f4"), rng.random((len(pts), 2)).astype("f4")
    out["ndvi"], out["ndvi_bounds"] = ndvi.astype("f4"), np.array([tr.c - ORIGIN[0], tr.f - ORIGIN[1] - 10 * ndvi.shape[0],
                                                                   tr.c - ORIGIN[0] + 10 * ndvi.shape[1], tr.f - ORIGIN[1]])
    with rasterio.open(DATA / "truecolour.tif") as d:
        out["truecolour"] = d.read().transpose(1, 2, 0)
    out["box"] = np.array(box.bounds)
    np.savez(DATA / f"{name}{'_refined' * refined}.npz", **out)
    faces = {k[:-7]: len(v) for k, v in out.items() if k.endswith(".starts")}
    print(json.dumps({"crop": name, "buildings": len(g), "trees": len(pts), "faces": faces}), f"{time.time() - t:.0f}s")


if __name__ == "__main__":
    model() if sys.argv[1] == "model" else crop(sys.argv[1], "refined" in sys.argv[2:])
