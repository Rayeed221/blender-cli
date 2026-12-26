"""Refine everything around the photographed square, where no open drone photo exists.

  python refine_city.py poles       fetch poles and lamps seen in street photos (needs MAPILLARY_TOKEN) -> data/refine_poles.npz
  python refine_city.py buildings   add missing buildings and drop vanished ones -> data/refine_city.npz

Run after refine.py. Buildings keep their mapped position here: without a photo there is nothing to check it against.
"""
import json, os, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio, shapely
from scipy import ndimage
from scipy.spatial import cKDTree

import build_city as B
import refine as F

def lonlat(x, y):
    return B.TO_UTM.transform(np.asarray(x) + B.ORIGIN[0], np.asarray(y) + B.ORIGIN[1], direction="INVERSE")


# ---------- trees

def green_trees(greenness, box, free, fields=None, step=6.0, seed=5):
    """Trees where the satellite sees green and the ground is free: x, y, crown radius, height.

    The numbers were set on the photographed square: there, tree cover comes within 10 percentage points of the
    drone photo in 94% of the 100 m blocks. On `fields` green mostly means grass and crops, so few trees are kept.
    """
    x0, y0, x1, y1 = box.bounds
    rng = np.random.default_rng(seed)
    gx, gy = np.meshgrid(np.arange(x0, x1, step), np.arange(y0, y1, step))
    p = np.column_stack([gx.ravel(), gy.ravel()]) + rng.uniform(-.46 * step, .46 * step, (gx.size, 2))
    p = p[rng.random(len(p)) < np.clip((greenness(p) - .15) / .20, 0, 1)]
    i, j = (y1 - p[:, 1]).astype(int).clip(0, free.shape[0] - 1), (p[:, 0] - x0).astype(int).clip(0, free.shape[1] - 1)
    keep = free[i, j]
    if fields is not None:
        keep &= ~fields[i, j] | (rng.random(len(p)) < .08)
    p = p[keep]
    r = rng.uniform(2.2, 4.6, len(p))
    return np.column_stack([p, r, crown_height(r)])


def crown_height(radius):
    return 2.6 + 1.7 * radius


# ---------- poles

def fetch_poles(box, cell=500.0):
    """Every pole and street light Mapillary detected in the box: kind and position. No photo is downloaded."""
    head = {"Authorization": "OAuth " + os.environ["MAPILLARY_TOKEN"], "User-Agent": "open-city-model/1.0"}
    want = "object--street-light,object--support--utility-pole,object--support--pole"

    def get(c, tries=4):
        x, y, s = c
        lon, lat = lonlat([x, x + s], [y, y + s])
        url = (f"https://graph.mapillary.com/map_features?fields=id,object_value,geometry&limit=2000&object_values={want}"
               f"&bbox={lon[0]:.6f},{lat[0]:.6f},{lon[1]:.6f},{lat[1]:.6f}")
        for k in range(tries):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=50) as f:
                    found = json.load(f)["data"]
                break
            except OSError:
                if k == tries - 1:
                    raise
                time.sleep(2 + 3 * k)
        if len(found) >= 2000:
            return [o for q in ((x, y), (x + s / 2, y), (x, y + s / 2), (x + s / 2, y + s / 2)) for o in get((*q, s / 2))]
        return found
    x0, y0, x1, y1 = box.bounds
    cells = [(x, y, cell) for x in np.arange(x0, x1, cell) for y in np.arange(y0, y1, cell)]
    with ThreadPoolExecutor(8) as pool:
        found = {o["id"]: o for part in pool.map(get, cells) for o in part}
    ll = np.array([o["geometry"]["coordinates"] for o in found.values()])
    return dict(kind=np.array([o["object_value"] for o in found.values()]), xy=np.column_stack(B.TO_UTM.transform(*ll.T)) - B.ORIGIN)


# ---------- buildings

def outline_shift(theirs, ours, first=25, last=40):
    """Move per outline of `theirs` onto `ours`, from the pairs that clearly show the same building nearby."""
    a, b = (shapely.get_coordinates(shapely.centroid(g)) for g in (theirs, ours))
    area_a, area_b = shapely.area(theirs), shapely.area(ours)
    d, k = cKDTree(b).query(a, distance_upper_bound=12)
    same = np.isfinite(d)
    same[same] = np.abs(np.log(area_a[same] / np.maximum(area_b[k[same]], 1e-6))) < .2
    off, at = b[k[same]] - a[same], a[same]
    n = min(first, len(at))
    rough = np.median(off[cKDTree(at).query(a, k=n)[1].reshape(len(a), -1)], 1)
    good = np.hypot(*(off - rough[same]).T) < 3  # the rest are pairs of different houses
    n = min(last, int(good.sum()))
    return np.median(off[good][cKDTree(at[good]).query(a, k=n)[1].reshape(len(a), -1)], 1)


def compare(ours, updated, theirs, present, tall, not_built, keep_clear=None):
    """Which of our buildings are gone and which of theirs are missing here.

    Nothing is added on `keep_clear`: outlines there are platform roofs, trains, containers or parts of a landmark.
    present(xy, size): share of the 2023 satellite map that shows a building there; tall(xy): its height.
    """
    c, q = (shapely.get_coordinates(shapely.centroid(g)) for g in (ours, theirs))
    gone = (updated < "2024") & (shapely.area(ours) >= 30) & (F.cover(ours, theirs) < .1) & (present(c, 5) < .25)
    new = (shapely.area(theirs) >= 30) & (F.cover(theirs, ours) < .1) & (present(q, 1) > .5) & (tall(q) > 2.5)
    new &= F.cover(theirs, not_built) < .35
    if keep_clear is not None:
        new &= F.cover(theirs, keep_clear) < .03
    return gone, new


def buildings(box):
    m, fix = np.load(B.DATA / "buildings.npz"), np.load(B.DATA / "refine_buildings.npz", allow_pickle=True)
    everything, a = B.read("building", ["sources"])
    k = np.flatnonzero(shapely.contains_xy(box, m["xy"]))
    g = everything[m["row"][k]]
    updated = np.array([max((s.get("update_time") or "" for s in v or []), default="") for v in a["sources"][m["row"][k]]])
    slot = np.full(len(m["row"]), -1)
    slot[k] = np.arange(len(k))
    at = slot[fix["index"]]
    g[at] = shapely.from_wkb(fix["shape"])
    seen, gone = np.zeros(len(g), bool), np.zeros(len(g), bool)
    seen[at], gone[at] = fix["inside"], fix["gone"]

    google, sure = F.google_outlines(box)
    google = google[sure >= .65]
    google = F.move(google, outline_shift(google, g))
    c = shapely.get_coordinates(shapely.centroid(google))
    google = google[~shapely.contains_xy(F.square(), c) & shapely.contains_xy(box, c)]
    s, a = B.read("segment", ["class", "subtype"])
    r = shapely.intersects(box, s) & B.in_list(a["class"], B.MAJOR | {"tertiary"})
    track = s[shapely.intersects(box, s) & (a["subtype"] == "rail") & ~B.in_list(a["class"], {"subway", "light_rail", "monorail"})]
    sites = B.landmark_sites(box)
    clear = np.r_[shapely.buffer(track, 4), sites["campus"], sites["yard"], sites["station"].buffer(45)]
    water, _ = B.read("water", [])
    water = shapely.make_valid(water[shapely.intersects(box, water)])
    with rasterio.open(B.DATA / "heights.tif") as d:
        high, there = np.nan_to_num(d.read())
        t = d.transform
    cell = lambda p: (((t.f - B.ORIGIN[1] - p[:, 1]) / 2).astype(int).clip(0, high.shape[0] - 1), ((p[:, 0] + B.ORIGIN[0] - t.c) / 2).astype(int).clip(0, high.shape[1] - 1))
    present = lambda p, size: ndimage.maximum_filter(there, size)[cell(p)]
    high = ndimage.median_filter(high, 3)
    lost, new = compare(g, updated, google, present, lambda p: high[cell(p)],
                        np.r_[shapely.buffer(s[r], [B.ROAD_WIDTH[c] / 2 for c in a["class"][r]]), water], clear)
    gone |= lost & ~seen
    keep = gone | np.isin(np.arange(len(g)), at)
    added = np.r_[shapely.from_wkb(fix["added"]), google[new]]
    n = len(fix["added"])
    return dict(index=k[keep], shape=g[keep], gone=gone[keep], inside=seen[keep], added=added, added_seen=np.arange(len(added)) < n,
                added_height=np.r_[fix["added_height"], high[cell(shapely.get_coordinates(shapely.centroid(google[new])))]])


def overlap(shapes, others):
    """Square metres of each shape covered by the others."""
    i, j = shapely.STRtree(others).query(shapes, predicate="intersects")
    return np.bincount(i, shapely.area(shapely.intersection(shapes[i], others[j])), len(shapes))


def clear_decks(g, h, spans, thickness=1.2, gap=.6):
    """Keep buildings out of raised roads and tracks.

    A building that a deck only clips loses that part. One that stands mostly below it is lowered to fit under,
    because the satellite height there is the height of the deck. Height 0 means there is no room for it.
    """
    from collections import Counter
    boxes, under = [], []
    for path, width in spans:
        p = np.asarray(path, float)
        v = np.diff(p[:, :2], axis=0)
        side = np.column_stack([-v[:, 1], v[:, 0]]) / np.maximum(np.hypot(*v.T), 1e-9)[:, None] * (width / 2 + gap)
        a, b = p[:-1, :2], p[1:, :2]
        boxes.append(shapely.polygons(np.stack([a + side, b + side, b - side, a - side, a + side], 1)))
        under.append(np.minimum(p[:-1, 2], p[1:, 2]) - thickness)
    boxes, under = shapely.make_valid(np.concatenate(boxes)), np.concatenate(under)
    g, h, note = g.copy(), h.copy(), Counter()
    i, j = shapely.STRtree(boxes).query(g, predicate="intersects")
    hit = h[i] + 1.5 > under[j]
    for k in np.unique(i[hit]):
        decks = j[hit][i[hit] == k]
        rest = shapely.difference(g[k], shapely.union_all(boxes[decks]))
        parts = shapely.get_parts(rest)
        parts = parts[shapely.get_type_id(parts) == 3]
        rest = parts[shapely.area(parts).argmax()] if len(parts) else rest
        if rest.area >= max(.5 * g[k].area, 8):
            g[k], what = rest, "trimmed"
        elif under[decks].min() - 1.5 >= 2.6:
            h[k], what = under[decks].min() - 1.5, "lowered"
        else:
            h[k], what = 0, "removed"
        note[what] += 1
    return g, h, dict(note)


def main(what):
    t, box = time.time(), B.crop_box("east")
    if what == "poles":
        o = fetch_poles(box)
        np.savez(B.DATA / "refine_poles.npz", **o)
        print(len(o["kind"]), "poles and lamps")
    elif what == "buildings":
        r = buildings(box)
        wkb = lambda g: np.array(shapely.to_wkb(g), dtype=object)
        np.savez(B.DATA / "refine_city.npz", **{**r, "shape": wkb(r["shape"]), "added": wkb(r["added"])})
        print(f"outside the photo: {int((~r['added_seen']).sum())} added, {int((r['gone'] & ~r['inside']).sum())} removed")
    print(f"{what} done, {time.time() - t:.0f}s")


if __name__ == "__main__":
    main(sys.argv[1])
