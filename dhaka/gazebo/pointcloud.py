"""Labelled point clouds from the 3D city, for training.

  pip install numpy scipy pillow embreex
  python3 pointcloud.py map                                     one cloud of the whole square -> map.ply
  python3 pointcloud.py scans --test ~/dhaka_khilgaon           LiDAR scans of drone flights -> dataset/ (SemanticKITTI layout)
Run it from the world folder; --help lists the settings.
"""
import argparse, io, json, struct
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

HERE = Path(__file__).resolve().parent
CLASSES = ["unlabeled", "ground", "road", "building", "vegetation", "vehicle", "pole", "structure", "water"]
COLOURS = [(0, 0, 0), (150, 120, 90), (110, 110, 120), (220, 170, 60), (60, 160, 60), (220, 50, 50), (240, 240, 60), (90, 140, 220), (40, 90, 200)]


def class_of(material):
    kind = material.rsplit("_", 1)[0]
    if kind in ("plaster", "brick", "trim", "roof", "tank") or (kind == "glass" and material != "glass"):
        return 3
    if material in ("bark", "lm_leaf") or kind == "leaf":
        return 4
    if material in ("glass", "tyre") or kind in ("car", "bus", "cng", "rickshaw"):
        return 5
    return 6 if material == "pole" else 1 if kind == "ground" else 7  # structure: metro, flyover, station, monuments, trains, containers


class City:
    """The triangles of a world folder made by simulator.py, x east, y north, z up."""

    def __init__(self, folder):
        self.folder = Path(folder).expanduser().resolve()
        mesh = next(self.folder.glob("models/dhaka_*/meshes/city.glb"))
        b = mesh.read_bytes()
        n = struct.unpack_from("<I", b, 12)[0]
        doc, blob = json.loads(b[20:20 + n]), memoryview(b)[28 + n:]

        def array(i):
            a = doc["accessors"][i]
            width, kind = {"VEC3": 3, "VEC2": 2, "SCALAR": 1}[a["type"]], {5126: "<f4", 5125: "<u4"}[a["componentType"]]
            return np.frombuffer(blob, kind, a["count"] * width, doc["bufferViews"][a["bufferView"]]["byteOffset"]).reshape(-1, width)

        tri, uv, mat, self.names, self.images = [], [], [], [], []
        for m in doc["meshes"]:
            p = m["primitives"][0]
            if m["name"] == "beyond":  # the empty plain around the city
                continue
            index = array(p["indices"]).reshape(-1, 3)
            tri.append((array(p["attributes"]["POSITION"])[:, [0, 2, 1]] * np.array([1, -1, 1], "f4"))[index])
            uv.append(array(p["attributes"]["TEXCOORD_0"])[index])
            mat.append(np.full(len(index), len(self.names)))
            pbr = doc["materials"][p["material"]]["pbrMetallicRoughness"]
            if "baseColorTexture" in pbr:
                v = doc["bufferViews"][doc["images"][doc["textures"][pbr["baseColorTexture"]["index"]]["source"]]["bufferView"]]
                image = np.asarray(Image.open(io.BytesIO(blob[v["byteOffset"]:v["byteOffset"] + v["byteLength"]])))
            else:
                c = np.array(pbr["baseColorFactor"][:3])
                image = np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055)[None, None] * 255
            self.names.append(m["name"])
            self.images.append(image.astype("u1"))
        self.tri, self.uv, self.mat = map(np.concatenate, (tri, uv, mat))
        self.kind = np.array([class_of(n) for n in self.names], "u1")
        self.ground = np.asarray(Image.open(mesh.with_name("ground_kinds.png")))
        n = np.cross(self.tri[:, 1] - self.tri[:, 0], self.tri[:, 2] - self.tri[:, 0]).astype("f8")
        self.area = np.linalg.norm(n, axis=1) / 2
        self.normal = n / np.maximum(self.area, 1e-12)[:, None] / 2

    def look(self, face, u, v):
        """Class and colour of points on triangles: corner 0 + u * edge 1 + v * edge 2."""
        a = self.uv[face]
        at = a[:, 0] + u[:, None] * (a[:, 1] - a[:, 0]) + v[:, None] * (a[:, 2] - a[:, 0])
        mat, label = self.mat[face], self.kind[self.mat[face]]
        colour = np.zeros((len(face), 3), "u1")
        for m in np.unique(mat):
            s = np.flatnonzero(mat == m)
            h, w = self.images[m].shape[:2]
            t = at[s] % 1 if not self.names[m].startswith("ground_") else np.clip(at[s], 0, 1 - 1e-6)
            colour[s] = self.images[m][(t[:, 1] * h).astype(int), (t[:, 0] * w).astype(int)]
            if self.names[m].startswith("ground_"):
                i, j = map(int, self.names[m][-2:])
                k = np.array(self.ground.shape) / 2
                label[s] = self.ground[((i + t[:, 1]) * k[0]).astype(int), ((j + t[:, 0]) * k[1]).astype(int)]
        return label, colour

    def rays(self, start, way):
        """First hit of each ray: triangle (-1 for none), distance, place on the triangle."""
        if not hasattr(self, "scene"):
            from embreex import rtcore_scene
            from embreex.mesh_construction import TriangleMesh
            self.scene = rtcore_scene.EmbreeScene()
            self.mesh = TriangleMesh(self.scene, self.tri.astype("f4"))
        r = self.scene.run(np.ascontiguousarray(start, "f4"), np.ascontiguousarray(way, "f4"), query="INTERSECT", output=True)
        return r["primID"].astype(int), r["tfar"], r["u"], r["v"]


def write_ply(path, xyz, rgb, label):
    a = np.empty(len(xyz), np.dtype([("p", "<f4", 3), ("c", "u1", 3), ("l", "u1")]))
    a["p"], a["c"], a["l"] = xyz, rgb, label
    head = f"ply\nformat binary_little_endian 1.0\ncomment classes: {', '.join(f'{i} {n}' for i, n in enumerate(CLASSES))}\nelement vertex {len(a)}\n"
    head += "".join(f"property float {k}\n" for k in "xyz") + "".join(f"property uchar {k}\n" for k in ("red", "green", "blue", "label")) + "end_header\n"
    Path(path).write_bytes(head.encode() + a.tobytes())


def whole_map(city, count, rng):
    """Random points on every surface, evenly spread."""
    face = rng.choice(len(city.tri), count, p=city.area / city.area.sum())
    u, v = rng.random((2, count))
    over = u + v > 1
    u[over], v[over] = 1 - u[over], 1 - v[over]
    t = city.tri[face]
    xyz = t[:, 0] + u[:, None] * (t[:, 1] - t[:, 0]) + v[:, None] * (t[:, 2] - t[:, 0])
    return xyz, *city.look(face, u, v)


def flight(top, cell, corner, length, step, rng, low, high, gap=3.0):
    """A smooth path at one height that keeps `gap` metres from everything: positions every `step` metres."""
    wide = gap / cell + 2 ** .5  # both ends can lie half a diagonal from the middle of their cell
    r = int(np.ceil(wide))
    disc = np.hypot(*np.mgrid[-r:r + 1, -r:r + 1]) <= wide
    near = ndimage.maximum_filter(top, footprint=disc)
    for attempt in range(200):
        z = rng.uniform(low, high + attempt // 20)  # nothing open there: try a little higher
        free = near + gap < z
        free[:5], free[-5:], free[:, :5], free[:, -5:] = False, False, False, False
        parts, n = ndimage.label(free)
        size = np.bincount(parts.ravel())
        size[0] = 0
        if n == 0 or size.max() < .008 * free.size:
            continue
        open_cells = np.argwhere(parts == size.argmax())
        name = np.full(free.shape, -1)
        name[tuple(open_cells.T)] = np.arange(len(open_cells))
        edges = []
        for di, dj in ((0, 1), (1, 0), (1, 1), (1, -1)):
            i, j = open_cells.T
            ok = (i + di < free.shape[0]) & (j + dj < free.shape[1]) & (j + dj >= 0)
            a, b = np.flatnonzero(ok), name[i[ok] + di, j[ok] + dj]
            edges.append((a[b >= 0], b[b >= 0], np.full((b >= 0).sum(), np.hypot(di, dj))))
        a, b, w = map(np.concatenate, zip(*edges))
        graph = csr_matrix((w, (a, b)), shape=(len(open_cells),) * 2)
        path, here = [], rng.integers(len(open_cells))
        while len(path) * cell < length * 1.3 + 40:
            far, back = dijkstra(graph, directed=False, indices=here, return_predecessors=True)
            goal = rng.choice(np.flatnonzero(np.isfinite(far) & (far * cell > min(150, far[np.isfinite(far)].max() * cell / 2))))
            leg = [goal]
            while leg[-1] != here:
                leg.append(back[leg[-1]])
            path += leg[::-1][:-1]
            here = goal
        line = open_cells[path][:, ::-1] * cell + corner + cell / 2
        for smooth in (6, 3, 1.5):
            p = ndimage.gaussian_filter1d(line, smooth / cell, axis=0, mode="nearest")
            d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
            s = np.arange(0, length, step)
            if d[-1] < length:
                continue
            q = np.column_stack([np.interp(s, d, p[:, 0]), np.interp(s, d, p[:, 1])])
            i = ((q - corner) / cell).astype(int)
            if free[i[:, 1], i[:, 0]].all():
                return np.column_stack([q, np.full(len(q), z)])
    raise SystemExit("No open path found: raise --high")


def attitude(p, rng):
    """Rotation matrices of a drone along a path: nose forward, small tilts. Sensor x forward, y left, z up."""
    d = np.gradient(ndimage.gaussian_filter1d(p, 2, axis=0, mode="nearest"), axis=0)
    yaw = np.arctan2(d[:, 1], d[:, 0])
    pitch, roll = (ndimage.gaussian_filter1d(rng.normal(0, 1, len(p)), 3, mode="nearest") * np.radians(8) for _ in range(2))
    pitch = pitch + np.radians(4)  # leans forward to fly
    cy, sy, cp, sp, cr, sr = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch), np.cos(roll), np.sin(roll)
    return np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr], [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr], [-sp, cp * sr, cp * cr]]).transpose(2, 0, 1)


def scan(city, place, turn, a, rng):
    """One turn of the LiDAR: points in the sensor frame, brightness 0-1, class."""
    up, round_ = np.radians(np.linspace(*a.fov, a.rows)), np.linspace(np.pi, -np.pi, a.columns, endpoint=False)
    e, z = np.meshgrid(up, round_, indexing="ij")
    ray = np.stack([np.cos(e) * np.cos(z), np.cos(e) * np.sin(z), np.sin(e)], 2).reshape(-1, 3)
    way = ray @ turn.T
    face, dist, u, v = city.rays(np.broadcast_to(place, way.shape), way)
    ok = (face >= 0) & (dist > .5) & (dist < a.reach) & (rng.random(len(ray)) > .01)
    face, dist = face[ok], dist[ok] + rng.normal(0, a.noise, ok.sum())
    label, colour = city.look(face, u[ok], v[ok])
    slant = np.abs((city.normal[face] * way[ok]).sum(1))
    return ray[ok] * dist[:, None], colour.mean(1) / 255 * slant, label


def dataset(a):
    out, rng, seen, split = Path(a.out).expanduser(), np.random.default_rng(a.seed), np.zeros(len(CLASSES)), {"train": [], "valid": [], "test": []}
    number = 0
    for part, folder, flights in (("train", a.train, a.flights), ("valid", a.test, a.test_flights)):
        if folder is None:
            continue
        city, cell = City(folder), 2.0
        (x0, y0), (x1, y1) = city.tri[..., :2].min((0, 1)), city.tri[..., :2].max((0, 1))
        k = int(cell / .5)  # height of the city, half a metre apart, then the highest of each cell
        nx, ny = int((x1 - x0) / cell), int((y1 - y0) / cell)
        gx, gy = np.meshgrid(x0 + (np.arange(nx * k) + .5) / 2, y0 + (np.arange(ny * k) + .5) / 2)
        face, d, _, _ = city.rays(np.column_stack([gx.ravel(), gy.ravel(), np.full(gx.size, 500)]), np.tile([0, 0, -1.], (gx.size, 1)))
        top = np.where(face >= 0, 500 - d, 0).reshape(ny * k, nx * k).reshape(ny, k, nx, k).max((1, 3))
        for f in range(flights):  # heights spread evenly from low to high
            low, high = a.low + np.array([f, f + 1]) / flights * (a.high - a.low)
            p = flight(top, cell, np.array([x0, y0]), a.scans * a.speed * a.every, a.speed * a.every, rng, low, high)[:a.scans]
            turns = attitude(p, rng)
            to = out / "sequences" / f"{number:02d}"
            (to / "velodyne").mkdir(parents=True, exist_ok=True), (to / "labels").mkdir(exist_ok=True)
            for i in range(len(p)):
                xyz, bright, label = scan(city, p[i], turns[i], a, rng)
                np.column_stack([xyz, bright]).astype("<f4").tofile(to / f"velodyne/{i:06d}.bin")
                label.astype("<u4").tofile(to / f"labels/{i:06d}.label")
                seen += np.bincount(label, minlength=len(CLASSES))
            np.savetxt(to / "poses.txt", np.concatenate([turns, p[:, :, None]], 2).reshape(-1, 12), fmt="%.6f")
            np.savetxt(to / "times.txt", np.arange(len(p)) * a.every, fmt="%.3f")
            unit = "1 0 0 0 0 1 0 0 0 0 1 0\n"
            (to / "calib.txt").write_text("".join(f"{k}: {unit}" for k in ("P0", "P1", "P2", "P3", "Tr")))
            split[part].append(number)
            print(f"flight {number:02d}: {city.folder.name}, {len(p)} scans at {p[0, 2]:.0f} m", flush=True)
            number += 1
    rows = lambda name, values: f"{name}:\n" + "".join(f"  {i}: {v}\n" for i, v in enumerate(values))
    (out / "dhaka.yaml").write_text(
        "# simulated scans; colours are blue, green, red as in SemanticKITTI\n" + rows("labels", CLASSES) + rows("color_map", [list(c[::-1]) for c in COLOURS]) + rows("content", (seen / seen.sum()).round(6))
        + rows("learning_map", range(len(CLASSES))) + rows("learning_map_inv", range(len(CLASSES))) + rows("learning_ignore", [str(i == 0) for i in range(len(CLASSES))])
        + "split:\n" + "".join(f"  {k}: {v}\n" for k, v in split.items()))
    print(json.dumps({"scans": number * a.scans, "points": int(seen.sum()), "share": {c: round(float(s), 4) for c, s in zip(CLASSES, seen / seen.sum())}}))


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = a.add_subparsers(dest="job", required=True)
    m = sub.add_parser("map", formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    m.add_argument("--world", default=HERE, help="world folder")
    m.add_argument("--points", type=int, default=5_000_000)
    m.add_argument("--out", default="map.ply")
    s = sub.add_parser("scans", formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    s.add_argument("--train", default=HERE, help="world folder to train on")
    s.add_argument("--test", help="another world folder, kept apart to measure the result")
    s.add_argument("--flights", type=int, default=8)
    s.add_argument("--test-flights", type=int, default=2)
    s.add_argument("--scans", type=int, default=50, help="per flight")
    s.add_argument("--every", type=float, default=.5, help="seconds between scans")
    s.add_argument("--speed", type=float, default=5, help="metres per second")
    s.add_argument("--low", type=float, default=8, help="lowest flight height in metres")
    s.add_argument("--high", type=float, default=60, help="highest flight height in metres")
    s.add_argument("--rows", type=int, default=32, help="laser beams of the sensor")
    s.add_argument("--columns", type=int, default=1024, help="points per turn and beam")
    s.add_argument("--fov", type=float, nargs=2, default=(-45, 15), help="lowest and highest beam in degrees")
    s.add_argument("--reach", type=float, default=120, help="range in metres")
    s.add_argument("--noise", type=float, default=.02, help="range error in metres")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--out", default="dataset")
    for x in (m, s):
        x.epilog = "classes: " + ", ".join(f"{i} {n}" for i, n in enumerate(CLASSES))
    a = a.parse_args()
    if a.job == "scans":
        return dataset(a)
    xyz, label, rgb = whole_map(City(a.world), a.points, np.random.default_rng(1))
    write_ply(a.out, xyz, rgb, label)
    print(json.dumps({"points": len(xyz), "share": dict(zip(CLASSES, (np.bincount(label, minlength=len(CLASSES)) / len(label)).round(4).tolist()))}))


if __name__ == "__main__":
    main()
