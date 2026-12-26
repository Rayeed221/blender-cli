"""Refine one square of the city against an open drone photo and other open data.

  python refine.py photo      fetch the drone photo of the square -> data/refine_photo.npy
  python refine.py google     fetch Google's building outlines -> data/google_buildings.csv
  python refine.py objects    fetch poles, lamps and signs seen in street photos (needs MAPILLARY_TOKEN) -> data/refine_objects.npz
  python refine.py buildings  move every building onto the photo -> data/refine_buildings.npz

The square, its photo and the photo's credit are in config.json under "refine".
"""
import csv, gzip, json, os, sys, time, urllib.request

import numpy as np
import rasterio, shapely
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import Window, from_bounds
from scipy import ndimage
from scipy.spatial import cKDTree

import build_city as B

R = B.CFG["refine"]
RES, MARGIN = .15, 25.0  # photo pixel in metres, and photo kept around the square
WAYS = 6                 # edge directions told apart when matching outlines


def square(margin=0.0):
    (x, y), h = R["center"], R["size"] / 2 + margin
    return shapely.box(x - h, y - h, x + h, y + h)


def fetch_photo():
    x0, y0, x1, y1 = square(MARGIN).bounds
    n = round((x1 - x0) / RES)
    to = rasterio.transform.from_origin(x0 + B.ORIGIN[0], y1 + B.ORIGIN[1], RES, RES)
    out = np.zeros((3, n, n), "u1")
    for url in R["photos"]:
        with rasterio.open("/vsicurl/" + url, overview_level=1) as s:  # the 12 cm copy inside the file
            w = from_bounds(*transform_bounds(B.CFG["crs"], s.crs, to.c, to.f - n * RES, to.c + n * RES, to.f), s.transform)
            w = w.intersection(Window(0, 0, s.width, s.height)).round_offsets().round_lengths()
            part = np.zeros_like(out)
            reproject(s.read([1, 2, 3], window=w), part, src_transform=s.window_transform(w), src_crs=s.crs,
                      dst_transform=to, dst_crs=B.CFG["crs"], resampling=Resampling.bilinear)
        new = (out.sum(0) == 0) & (part.sum(0) > 0)
        out[:, new] = part[:, new]
    return out


GOOGLE = "https://storage.googleapis.com/open-buildings-data/v3/polygons_s2_level_4_gzip/375_buildings.csv.gz"


def fetch_google(path):
    """Keep only this city's rows of Google's outline file, which is 3.6 GB and is never stored."""
    w, s, e, n = B.CFG["lonlat_bounds"]
    with urllib.request.urlopen(GOOGLE, timeout=60) as f, open(path, "w") as out:
        for row in gzip.open(f, "rt"):
            lat, lon = row.split(",", 2)[:2]
            if lat[:1].isdigit() and s < float(lat) < n and w < float(lon) < e:
                out.write(row)


# ---------- buildings onto the photo

def edge_maps(photo, sigma=1.2):
    """Edge strength per direction, evened out so that one bright roof cannot decide a match."""
    maps = np.zeros((WAYS, *photo.shape[1:]), "f4")
    for c in photo.astype("f4"):
        c = ndimage.gaussian_filter(c, sigma)
        gx, gy = ndimage.sobel(c, 1), ndimage.sobel(c, 0)
        m, a = np.hypot(gx, gy), np.arctan2(gy, gx) % np.pi
        for k in range(WAYS):
            maps[k] += m * np.maximum(0, 1 - np.abs((a - k * np.pi / WAYS + np.pi / 2) % np.pi - np.pi / 2) / (np.pi / WAYS))
    total = maps.sum(0)
    return maps * np.minimum(1, np.percentile(total, 93) / np.maximum(total, 1e-3))


def outline_samples(geoms, step):
    """Points along outlines, with the edge direction each one should show in the photo."""
    xy, who = shapely.get_coordinates(shapely.get_exterior_ring(geoms), return_index=True)
    same = who[1:] == who[:-1]
    a, b, k = xy[:-1][same], xy[1:][same], who[1:][same]
    d = b - a
    n = np.maximum((np.hypot(*d.T) / step).astype(int), 0)
    i = np.repeat(np.arange(len(a)), n)
    t = (np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n) + .5) / n[i]
    way = np.round((np.arctan2(d[:, 0], d[:, 1]) % np.pi) / (np.pi / WAYS)).astype(int) % WAYS
    return a[i] + d[i] * t[:, None], way[i], k[i]


def local_moves(geoms, photo, res, corner, reach=7.0, radius=55.0):
    """The move (east, north) per outline that best fits the photo, voted by the outlines around it."""
    maps = edge_maps(photo)
    pts, way, who = outline_samples(geoms, res)
    r = int(reach / res)
    off = np.arange(-r, r + 1)
    col, row = (pts[:, 0] - corner[0]) / res, (corner[1] - pts[:, 1]) / res
    votes = np.zeros((len(geoms), len(off), len(off)), "f4")
    h, w = photo.shape[1:]
    for i, dy in enumerate(off):          # dy, dx: pixels north and east
        for j, dx in enumerate(off):
            v = maps[way, (row - dy).astype(int).clip(0, h - 1), (col + dx).astype(int).clip(0, w - 1)]
            votes[:, i, j] = np.bincount(who, v, len(geoms))
    votes -= votes.mean((1, 2), keepdims=True)
    c = shapely.get_coordinates(shapely.centroid(geoms))
    near = cKDTree(c).query_ball_point(c, radius)
    moves = np.zeros((len(geoms), 2))
    yy, xx = np.meshgrid(off, off, indexing="ij")
    for k, n in enumerate(near):
        weight = np.exp(-np.hypot(*(c[n] - c[k]).T) ** 2 / (2 * (radius / 2) ** 2))
        s = ndimage.gaussian_filter(np.tensordot(weight, votes[n], 1), .8) - .02 * np.hypot(yy, xx)
        i, j = np.unravel_index(s.argmax(), s.shape)
        moves[k] = off[j] * res, off[i] * res
    return moves


# ---------- which buildings stand there

def cover(shapes, others):
    """Share of each shape covered by the others (which may overlap each other)."""
    i, j = shapely.STRtree(others).query(shapes, predicate="intersects")
    part = shapely.area(shapely.intersection(shapes[i], others[j]))
    return np.minimum(np.bincount(i, part, len(shapes)) / np.maximum(shapely.area(shapes), 1e-6), 1)


def google_outlines(area):
    corners = np.array(area.exterior.coords) + B.ORIGIN
    lon, lat = B.TO_UTM.transform(corners[:, 0], corners[:, 1], direction="INVERSE")
    wkt, sure = [], []
    with open(B.DATA / "google_buildings.csv") as f:  # latitude, longitude, area, confidence, outline, code
        for r in csv.reader(f):
            if min(lon) < float(r[1]) < max(lon) and min(lat) < float(r[0]) < max(lat):
                wkt.append(r[4]), sure.append(float(r[3]))
    g = shapely.transform(shapely.from_wkt(wkt), lambda a: np.column_stack(B.TO_UTM.transform(a[:, 0], a[:, 1])) - B.ORIGIN)
    return shapely.make_valid(g), np.array(sure)


def sample(photo, geoms, res, corner):
    """Per shape: median colour, share of green pixels, and how much the brightness varies."""
    from rasterio.features import rasterize
    h, w = photo.shape[1:]
    ids = rasterize(zip(geoms, range(1, len(geoms) + 1)), out_shape=(h, w), dtype="int32",
                    transform=rasterio.transform.from_origin(*corner, res, res))
    i = ids.ravel()
    order = np.argsort(i, kind="stable")
    order = order[np.searchsorted(i[order], 1):]
    n = np.bincount(i[order] - 1, minlength=len(geoms))
    px = photo.reshape(3, -1)[:, order].T.astype("f4")
    parts = np.split(px, np.cumsum(n)[:-1])
    colour = np.array([np.median(p, 0) if len(p) else (110, 105, 100) for p in parts])
    green = np.array([is_green(p.T).mean() if len(p) else 0 for p in parts])
    return colour, green, np.array([p.mean(1).std() if len(p) else 0 for p in parts])


def is_green(rgb):
    r, g, b = np.asarray(rgb, "f4")
    return (2 * g - r - b > 18) & (g > r * 1.03) & (g > b * 1.12)


def move(geoms, d):
    return shapely.set_coordinates(geoms.copy(), shapely.get_coordinates(geoms) + np.repeat(d, shapely.get_num_coordinates(geoms), 0))


def buildings(photo, res, corner, not_built):
    """Outlines on the photo, plus the ones missing from the map and minus the ones that are gone.

    `not_built` is the ground of roads and water: outlines there are buses or bridges.
    """
    m = np.load(B.DATA / "buildings.npz")
    everything, a = B.read("building", ["sources"])
    k = np.flatnonzero(shapely.contains_xy(square(RING), m["xy"]))
    updated = np.array([max((s.get("update_time") or "" for s in v or []), default="") for v in a["sources"][m["row"][k]]])
    g, xy, height = everything[m["row"][k]], m["xy"][k], m["height"][k].astype(float)
    inside = shapely.contains_xy(square(MARGIN - 5), xy)
    d = np.zeros((len(g), 2))
    d[inside] = local_moves(g[inside], photo, res, corner)
    # outside the photo the move fades out, so that the square joins the rest of the city
    far, at = cKDTree(xy[inside]).query(xy[~inside])
    d[~inside] = d[inside][at] * np.clip(1 - (far - 5) / (RING - MARGIN - 10), 0, 1)[:, None]
    g = move(g, d)

    google, sure = google_outlines(square(MARGIN - 5))
    google, sure = google[sure >= .65], sure[sure >= .65]
    google = move(google, local_moves(google, photo, res, corner, reach=9.0))
    _, green, _ = sample(photo, g, res, corner)
    with rasterio.open(B.DATA / "heights.tif") as s:
        tall, there = np.nan_to_num(s.read())
        c = np.array([g_.centroid.coords[0] for g_ in g]) + B.ORIGIN
        i, j = ((s.transform.f - c[:, 1]) / 2).astype(int), ((c[:, 0] - s.transform.c) / 2).astype(int)
        new = shapely.area(google) >= 12
        new &= (cover(google, g) < .1) & shapely.contains_xy(square(), shapely.get_coordinates(shapely.centroid(google)))
        c = shapely.get_coordinates(shapely.centroid(google)) + B.ORIGIN
        gi, gj = ((s.transform.f - c[:, 1]) / 2).astype(int), ((c[:, 0] - s.transform.c) / 2).astype(int)
    presence = ndimage.maximum_filter(there, 3)
    gone = inside & (cover(g, google) < .1) & (presence[i, j] < .25) & (updated < "2024") & (shapely.area(g) > 8)
    gone |= inside & (green > .85) & (updated < "2024") & (cover(g, google) < .1)
    colour, veg, _ = sample(photo, google, res, corner)
    new &= (veg < .6) & (cover(google, np.array([not_built])) < .35)
    add_h = np.maximum(ndimage.median_filter(tall, 3)[gi, gj], 2.8)
    return dict(index=k, shape=g, gone=gone, moved=d, inside=inside, added=google[new], added_height=add_h[new])


RING = 120.0  # moves fade out over this distance around the square


# ---------- roads in the gap between the buildings

STEP, SIDE, GRID = 3.0, 9.0, .25  # sample spacing along a road, search reach and grid across it
SHIFT = 5.0                       # a road may move this far
NARROW = {"residential": 3.6, "living_street": 2.4, "service": 2.4, "unclassified": 4.0, "tertiary": 6.5}
OFFSET = np.arange(-SIDE, SIDE + GRID / 2, GRID)


def free_space(blocked):
    """Distance to the nearest blocked cell on either side of every cell, in metres."""
    out = np.zeros(blocked.shape)
    run = np.zeros(len(blocked))
    for j in range(blocked.shape[1]):
        run = np.where(blocked[:, j], 0, run + GRID)
        out[:, j] = run
    return out


def smoothest(cost):
    """Column per row with the lowest total cost, moving at most two columns from row to row."""
    n, w = cost.shape
    best, back = cost[0].copy(), np.zeros((n, w), int)
    for i in range(1, n):
        options = np.full((5, w), np.inf)
        for s, extra in zip(range(5), (.7, .3, 0, .3, .7)):
            k = np.arange(w) + s - 2
            ok = (k >= 0) & (k < w)
            options[s, ok] = best[k[ok]] + extra
        back[i] = options.argmin(0)
        best = options.min(0) + cost[i]
    path = [int(best.argmin())]
    for i in range(n - 1, 0, -1):
        path.append(path[-1] + back[i, path[-1]] - 2)
    return np.array(path[::-1])


def fit_roads(lines, width, narrow, houses, fixed=()):
    """Slide each road into the free gap between the houses and give it the width of that gap.

    Returns one (N,2) line and one half width per point for each road. Ends in `fixed` stay where they are.
    """
    key = lambda p: (round(float(p[0]), 1), round(float(p[1]), 1))
    fixed, tree, out, half, ends = {key(p) for p in fixed}, shapely.STRtree(houses), [], [], {}
    middle, reach = len(OFFSET) // 2, int(SHIFT / GRID)
    cells = np.arange(middle - reach, middle + reach + 1)
    for k, line in enumerate(lines):
        n = max(int(line.length / STEP), 1) + 1
        t = np.linspace(0, line.length, n)
        at = lambda d: shapely.get_coordinates(shapely.line_interpolate_point(line, np.clip(d, 0, line.length)))
        p, v = at(t), at(t + 2) - at(t - 2)
        v /= np.maximum(np.hypot(*v.T), 1e-9)[:, None]
        across = np.column_stack([-v[:, 1], v[:, 0]])
        grid = (p[:, None] + OFFSET[None, :, None] * across[:, None]).reshape(-1, 2)
        blocked = np.zeros(len(grid), bool)
        blocked[tree.query(shapely.points(grid), predicate="intersects")[0]] = True
        blocked = blocked.reshape(n, -1)
        space = np.minimum(free_space(blocked), free_space(blocked[:, ::-1])[:, ::-1])
        need = max(int(round(min(narrow[k], width[k]) / 2 / GRID)), 1)
        total = np.pad(np.cumsum(blocked, 1), ((0, 0), (1, 0)))
        hit = (total[:, np.minimum(cells + need + 1, len(OFFSET))] - total[:, np.maximum(cells - need, 0)]) * GRID
        cost = 6 * hit - .8 * np.minimum(space[:, cells], width[k] / 2) + .12 * np.abs(OFFSET[cells])
        o = cells[smoothest(cost)]
        o = ndimage.median_filter(o, 5, mode="nearest")
        room = ndimage.minimum_filter1d(space[np.arange(n), o], 3, mode="nearest")
        half.append(np.clip(room - .25, .5, width[k] / 2))
        out.append(p + OFFSET[o][:, None] * across)
        for e in (0, -1):
            ends.setdefault(key(line.coords[e]), []).append((k, e, line.coords[e]))
    for name, who in ends.items():  # roads that met at a corner still meet
        spot = who[0][2] if name in fixed else np.mean([out[k][e] for k, e, _ in who], 0)
        for k, e, _ in who:
            out[k][e] = spot
    return out, half


def ribbon(line, half):
    """Road surface whose width changes along the way."""
    v = np.diff(line, axis=0)
    side = np.column_stack([-v[:, 1], v[:, 0]]) / np.maximum(np.hypot(*v.T), 1e-9)[:, None]
    a, b, ha, hb = line[:-1], line[1:], half[:-1, None], half[1:, None]
    boxes = shapely.polygons(np.stack([a + side * ha, b + side * hb, b - side * hb, a - side * ha, a + side * ha], 1))
    return shapely.union_all([*shapely.make_valid(boxes), *shapely.buffer(shapely.points(line), half, quad_segs=3)])


# ---------- trees and street objects

def find_trees(photo, keep_out):
    """Tree crowns in the photo: green, uneven (grass is smooth) and outside `keep_out`. Returns x, y, crown radius."""
    from rasterio.features import rasterize
    x0, _, _, y1 = square(MARGIN).bounds
    n = photo.shape[1] // 3
    fine = photo[:, :n * 3, :n * 3].mean(0).reshape(n, 3, n, 3)
    rgb = photo[:, :n * 3, :n * 3].reshape(3, n, 3, n, 3).mean((2, 4))
    rough = ndimage.uniform_filter(fine.std((1, 3)) + np.abs(ndimage.laplace(rgb.mean(0))) * .15, 5)
    crown = ndimage.uniform_filter((is_green(rgb) & (rough > 7)).astype("f4"), 5) > .55
    res = 3 * RES
    out = rasterize([(g, 1) for g in keep_out], out_shape=(n, n), transform=rasterio.transform.from_origin(x0, y1, res, res), dtype="uint8")
    crown &= out == 0
    room = ndimage.gaussian_filter(ndimage.distance_transform_edt(crown) * res, 1)
    i, j = np.nonzero((room == ndimage.maximum_filter(room, 5)) & (room > .75))
    order = np.argsort(-np.minimum(room[i, j], 4.5) + np.random.default_rng(5).uniform(0, .8, len(i)))
    p = np.column_stack([x0 + (j + .5) * res, y1 - (i + .5) * res])[order]
    r = np.minimum(room[i, j][order] * 1.15 + .5, 5.0)
    tree, kept = cKDTree(p), np.ones(len(p), bool)
    for k in range(len(p)):
        if kept[k]:
            for q in tree.query_ball_point(p[k], r[k] * 1.25):
                if q > k:
                    kept[q] = False
    return np.column_stack([p, r])[kept]


def roof_plants(photo, roofs, spacing=1.1, seed=5):
    """Points on roofs where the photo shows green."""
    x0, _, _, y1 = square(MARGIN).bounds
    a = np.arange(x0, x0 + photo.shape[2] * RES, spacing)
    p = np.stack(np.meshgrid(a, y1 - (a - x0)), -1).reshape(-1, 2) + np.random.default_rng(seed).uniform(-.4, .4, (len(a) ** 2, 2))
    i, j = ((y1 - p[:, 1]) / RES).astype(int).clip(0, photo.shape[1] - 1), ((p[:, 0] - x0) / RES).astype(int).clip(0, photo.shape[2] - 1)
    p = p[is_green(photo[:, i, j])]
    q, k = shapely.STRtree(shapely.buffer(roofs, -.5)).query(shapely.points(p), predicate="intersects")
    return p[q], k


def beside_roads(p, lines, half, houses, most=6.0):
    """Move street objects off the carriageway and out of houses, to the nearest road edge. Drops the ones too far off."""
    pts = np.concatenate(lines)
    h = np.concatenate(half)
    d, k = cKDTree(pts).query(p)
    away = p - pts[k]
    away /= np.maximum(np.hypot(*away.T), 1e-6)[:, None]
    q = pts[k] + away * (h[k] + .2)[:, None]
    ok = d < h[k] + most
    ok[shapely.STRtree(houses).query(shapely.points(q), predicate="intersects")[0]] = False
    order = np.flatnonzero(ok)
    near = cKDTree(q[order]).query_pairs(3.0, output_type="ndarray") if len(order) > 1 else np.empty((0, 2), int)
    ok[order[near[:, 1]]] = False  # the same pole seen twice
    return q, ok


def fetch_objects():
    """Poles, lamps and signs that Mapillary detected in street photos: kind and position. No photo is downloaded."""
    head = {"Authorization": "OAuth " + os.environ["MAPILLARY_TOKEN"], "User-Agent": "open-city-model/1.0"}
    x0, y0, x1, y1 = square().bounds
    found = {}
    for x in np.linspace(x0, x1, 5)[:-1]:
        for y in np.linspace(y0, y1, 5)[:-1]:
            step = R["size"] / 4
            lon, lat = B.TO_UTM.transform([x + B.ORIGIN[0], x + step + B.ORIGIN[0]], [y + B.ORIGIN[1], y + step + B.ORIGIN[1]], direction="INVERSE")
            url = f"https://graph.mapillary.com/map_features?fields=id,object_value,geometry&limit=2000&bbox={lon[0]},{lat[0]},{lon[1]},{lat[1]}"
            with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=60) as f:
                found.update({o["id"]: o for o in json.load(f)["data"]})
    ll = np.array([o["geometry"]["coordinates"] for o in found.values()])
    return dict(kind=np.array([o["object_value"] for o in found.values()]), xy=np.column_stack(B.TO_UTM.transform(ll[:, 0], ll[:, 1])) - B.ORIGIN)


def main(what):
    t = time.time()
    if what == "photo":
        np.save(B.DATA / "refine_photo.npy", fetch_photo())
    elif what == "google":
        fetch_google(B.DATA / "google_buildings.csv")
    elif what == "objects":
        o = fetch_objects()
        np.savez(B.DATA / "refine_objects.npz", **o)
        print(len(o["kind"]), "objects")
    elif what == "buildings":
        photo = np.load(B.DATA / "refine_photo.npy")
        n = photo.shape[1] // 3
        x0, _, _, y1 = square(MARGIN).bounds
        lines, a = B.read("segment", ["class", "subtype"])
        k = shapely.intersects(square(MARGIN), lines) & B.in_list(a["class"], B.MAJOR | {"tertiary"})
        water, _ = B.read("water", [])
        water = water[shapely.intersects(square(MARGIN), water)]
        not_built = shapely.union_all([*shapely.buffer(lines[k], [B.ROAD_WIDTH[c] / 2 for c in a["class"][k]]), *shapely.make_valid(water)])
        r = buildings(photo[:, :n * 3, :n * 3].reshape(3, n, 3, n, 3).mean((2, 4)), 3 * RES, (x0, y1), not_built)
        wkb = lambda g: np.array(shapely.to_wkb(g), dtype=object)
        np.savez(B.DATA / "refine_buildings.npz", **{**r, "shape": wkb(r["shape"]), "added": wkb(r["added"])})
        print(f"{int((r['inside'] & ~r['gone']).sum())} buildings kept, {len(r['added'])} added, {int(r['gone'].sum())} removed")
    print(f"{what} done, {time.time() - t:.0f}s")


if __name__ == "__main__":
    main(sys.argv[1])
