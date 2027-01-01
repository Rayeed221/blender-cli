"""Pure geometry helpers: shapely shapes in, flat mesh arrays out.

A mesh is a dict: v (N,3) float32, loops (L,) int32, starts (F,) int32, src (F,) int32.
`src` is the index of the input shape each face came from.
"""
import heapq
import numpy as np
import shapely


def explode(geoms):
    """Split into single polygons, counter-clockwise. Returns (polygons, source index)."""
    parts, src = shapely.get_parts(np.asarray(geoms, dtype=object), return_index=True)
    ok = (shapely.get_type_id(parts) == 3) & ~shapely.is_empty(parts)
    return shapely.orient_polygons(parts[ok]), src[ok]


def join(meshes):
    meshes = [m for m in meshes if len(m["starts"])]
    if not meshes:
        return dict(v=np.empty((0, 3), "f4"), loops=np.empty(0, "i4"), starts=np.empty(0, "i4"), src=np.empty(0, "i4"))
    nv = np.cumsum([0] + [len(m["v"]) for m in meshes])
    nl = np.cumsum([0] + [len(m["loops"]) for m in meshes])
    return dict(v=np.concatenate([m["v"] for m in meshes]).astype("f4"),
                loops=np.concatenate([m["loops"] + o for m, o in zip(meshes, nv)]).astype("i4"),
                starts=np.concatenate([m["starts"] + o for m, o in zip(meshes, nl)]).astype("i4"),
                src=np.concatenate([m["src"] for m in meshes]).astype("i4"))


def _rings(polys):
    """Open rings of every polygon: xy, polygon index, index of the next vertex, ring starts."""
    rings, pid = shapely.get_rings(polys, return_index=True)
    xy, rid = shapely.get_coordinates(rings, return_index=True)
    last = np.r_[rid[1:] != rid[:-1], True]
    xy, rid = xy[~last], rid[~last]
    count = np.bincount(rid, minlength=len(rings))
    start = np.r_[0, np.cumsum(count)[:-1]]
    i = np.arange(len(xy))
    nxt = np.where(np.r_[rid[1:] != rid[:-1], True], start[rid], i + 1)
    return xy, pid[rid], nxt, start, pid


def surface(geoms, z):
    """Triangulated flat faces, pointing up. z is a number or one value per input shape."""
    polys, src = explode(geoms)
    if not len(polys):
        return join([])
    tris, ti = shapely.get_parts(shapely.constrained_delaunay_triangles(polys), return_index=True)
    xy = shapely.get_coordinates(shapely.orient_polygons(tris)).reshape(-1, 4, 2)[:, :3].reshape(-1, 2)
    z = np.broadcast_to(np.asarray(z, float), (len(geoms),))[src[ti]]
    n = len(tris)
    return dict(v=np.column_stack([xy, np.repeat(z, 3)]).astype("f4"), loops=np.arange(3 * n, dtype="i4"),
                starts=np.arange(0, 3 * n, 3, dtype="i4"), src=src[ti].astype("i4"))


def walls(geoms, bottom, top):
    polys, src = explode(geoms)
    if not len(polys):
        return join([])
    xy, pid, nxt, _, _ = _rings(polys)
    n, s = len(xy), src[pid]
    lo, hi = (np.broadcast_to(np.asarray(a, float), (len(geoms),))[s] for a in (bottom, top))
    i = np.arange(n)
    return dict(v=np.r_[np.column_stack([xy, lo]), np.column_stack([xy, hi])].astype("f4"),
                loops=np.stack([i, nxt, nxt + n, i + n], 1).ravel().astype("i4"),
                starts=(i * 4).astype("i4"), src=s.astype("i4"))


def facade_uv(mesh, is_wall, floors, height, bay=3.2):
    """Per-corner (u, v) for walls: u counts window bays along the wall, v counts storeys up to the roof.

    Walls shorter than half a bay get u = 0 throughout, which the shader reads as "no windows".
    """
    uv = np.zeros((len(mesh["loops"]), 2), "f4")
    q = mesh["starts"][is_wall][:, None] + np.arange(4)
    p = mesh["v"][mesh["loops"][q]].astype(float)
    bays = np.round(np.hypot(*(p[:, 1, :2] - p[:, 0, :2]).T) / bay)
    src = mesh["src"][is_wall]
    uv[q, 0] = np.stack([0 * bays, bays, bays, 0 * bays], 1)
    uv[q, 1] = p[:, :, 2] / height[src][:, None] * floors[src][:, None]
    return uv


def prisms(geoms, bottom, top):
    """Walls plus roofs. Returns (mesh, is_roof per face). Floors are omitted: nothing sees them."""
    geoms = np.asarray(geoms, dtype=object)
    top = np.broadcast_to(np.asarray(top, float), (len(geoms),))
    w = walls(geoms, bottom, top)
    polys, src = explode(geoms)
    holes = shapely.get_num_interior_rings(polys) > 0
    plain, psrc = polys[~holes], src[~holes]
    if len(plain):
        xy, pid, _, start, _ = _rings(plain)
        roof = dict(v=np.column_stack([xy, top[psrc[pid]]]).astype("f4"), loops=np.arange(len(xy), dtype="i4"),
                    starts=start.astype("i4"), src=psrc.astype("i4"))
    else:
        roof = join([])
    court = surface(polys[holes], top[src[holes]])
    court["src"] = src[holes][court["src"]].astype("i4")
    return join([w, roof, court]), np.r_[np.zeros(len(w["starts"]), bool), np.ones(len(roof["starts"]) + len(court["starts"]), bool)]


def boxes(xy, size, z0, z1):
    """Axis-aligned boxes, given as centre, full width, bottom and top."""
    xy = np.asarray(xy, float).reshape(-1, 2)
    half = np.broadcast_to(np.asarray(size, float), (len(xy),)) / 2
    return prisms(shapely.box(xy[:, 0] - half, xy[:, 1] - half, xy[:, 0] + half, xy[:, 1] + half), z0, z1)[0]


def deck_heights(lines, target, ground_points, slope=0.06, step=10.0):
    """Height along raised lines: climbs from ground junctions at `slope`, level at `target`.

    Returns one (N,3) array per line. Lines sharing an endpoint get the same height there.
    """
    key = lambda p: (round(float(p[0]), 1), round(float(p[1]), 1))
    ground = {key(p) for p in ground_points}
    pts, graph, dist, goal = [], {}, {}, {}
    for line, t in zip(lines, target):
        n = max(int(np.ceil(line.length / step)), 1)
        c = shapely.get_coordinates(shapely.line_interpolate_point(line, np.linspace(0, line.length, n + 1)))
        pts.append(c)
        ks = [key(p) for p in c]
        for a, b, d in zip(ks, ks[1:], np.hypot(*np.diff(c, axis=0).T)):
            graph.setdefault(a, []).append((b, d))
            graph.setdefault(b, []).append((a, d))
        for k in ks:
            goal[k] = max(goal.get(k, 0), t)
    heap = [(0.0, k) for k in graph if k in ground]
    dist.update({k: 0.0 for _, k in heap})
    heapq.heapify(heap)
    while heap:
        d, k = heapq.heappop(heap)
        if d > dist[k]:
            continue
        for q, w in graph[k]:
            if d + w < dist.get(q, np.inf):
                dist[q] = d + w
                heapq.heappush(heap, (d + w, q))

    def z(k):
        run = goal[k] / slope
        f = min(dist.get(k, np.inf) / run, 1.0) if run else 0.0
        return goal[k] * f * f * (3 - 2 * f)
    return [np.column_stack([c, [z(key(p)) for p in c]]) for c in pts]


def decks(paths, width, thickness=1.2):
    """Box-section ribbons along 3D paths."""
    out = []
    for k, (p, w) in enumerate(zip(paths, width)):
        p = p + [0, 0, .02 + .3 * (k * .618034 % 1)]  # overlapping decks at one height would render black
        t = np.gradient(p[:, :2], axis=0)
        t /= np.maximum(np.hypot(*t.T), 1e-6)[:, None]
        side = np.column_stack([-t[:, 1], t[:, 0], np.zeros(len(p))]) * w / 2
        down = np.array([0, 0, thickness])
        ring = np.stack([p + side, p - side, p - side - down, p + side - down], 1)  # left, right, lower right, lower left
        n, i = len(p), np.arange(len(p) - 1) * 4
        quads = [np.stack([i + a, i + b, i + b + 4, i + a + 4], 1) for a, b in ((0, 1), (1, 2), (2, 3), (3, 0))]
        caps = np.array([[3, 2, 1, 0], np.array([0, 1, 2, 3]) + 4 * (n - 1)])
        f = np.concatenate(quads + [caps])
        out.append(dict(v=ring.reshape(-1, 3), loops=f.ravel(), starts=np.arange(len(f)) * 4, src=np.full(len(f), k)))
    return join(out)
