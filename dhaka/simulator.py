"""Export one square of the refined city as a Gazebo Harmonic world for ArduPilot.

  .venv/bin/python simulator.py motijheel          -> out/gazebo/dhaka_motijheel/{models,worlds}
  .venv/bin/python simulator.py khilgaon --size 800
The centre is a view of config.json. In the world x is true east, y true north, z up, in metres. The drone starts at
0,0,0 on open ground, and the world's latitude and longitude there are the real ones, so simulated GPS fits the real map.
"""
import argparse, json, struct
from pathlib import Path

import numpy as np
import shapely
from PIL import Image, ImageDraw
from pyproj import CRS, Transformer
from scipy import ndimage

from looks import all_looks, linear

HERE = Path(__file__).parent
CFG = json.load(open(HERE / "config.json"))
GROUND = .3  # height of the streets in the model; the flat ground of the world
# painted from below to above: colours of scene.py
PAINTED = dict(lake=(.030, .048, .035), river=(.040, .045, .040), park=(.105, .135, .045), ballast=(.15, .125, .105), street=(.17, .155, .14),
               pavement=(.30, .27, .235), road=(.095, .092, .09), avenue=(.070, .069, .070), marking=(.62, .61, .57), rails=(.22, .17, .14),
               lm_yard=(.21, .20, .185), lm_turf=(.085, .17, .035), lm_track=(.30, .085, .055))
SOLID = dict(flyover=(.30, .29, .27), metro=(.36, .345, .32), railbridge=(.36, .345, .32), lm_white=(.60, .585, .54), lm_shell=(.56, .53, .47),
             lm_concrete=(.40, .385, .355), lm_glass=(.030, .042, .045), lm_platform=(.31, .30, .28), lm_louvre=(.34, .30, .24), lm_pv=(.025, .03, .038),
             lm_pool=(.05, .16, .18), lm_yellow=(.62, .38, .05), lm_leaf=(.06, .14, .05))
VEHICLES = dict(  # boxes: low corner, high corner, "paint", "glass" or "tyre"
    car=[((-2.1, -.84, .28), (2.1, .84, .88), "paint"), ((-1.2, -.7, .88), (.9, .7, 1.45), "glass"), ((-1.7, -.86, 0), (1.7, .86, .3), "tyre")],
    bus=[((-5, -1.25, .45), (5, 1.25, 1.55), "paint"), ((-4.9, -1.22, 1.55), (4.95, 1.22, 2.4), "glass"), ((-5, -1.25, 2.4), (5, 1.25, 3.0), "paint"),
         ((-3.6, -1.2, 0), (3.6, 1.2, .45), "tyre")],
    cng=[((-1.3, -.64, .1), (.95, .64, .95), "paint"), ((-1.25, -.62, .95), (.75, .62, 1.55), "glass"), ((-1.35, -.68, 1.55), (.9, .68, 1.72), "paint")],
    rickshaw=[((-1.2, -.5, .35), (.1, .5, .85), "paint"), ((-1.25, -.55, 1.35), (0, .55, 1.75), "paint"), ((-1.0, -.3, 0), (1.2, .3, .6), "tyre"),
              ((.35, -.22, .6), (.7, .22, 1.6), "tyre")],
    coach=[((-9.9, -1.5, .7), (9.9, 1.5, 1.9), "paint"), ((-9.6, -1.48, 1.9), (9.6, 1.48, 2.7), "glass"), ((-9.9, -1.5, 2.7), (9.9, 1.5, 3.6), "paint"),
           ((-8, -1.2, 0), (8, 1.2, .7), "tyre")],
    container=[((-6.1, -1.22, 0), (6.1, 1.22, 2.55), "paint")])
COATS = dict(car=["#e8e8e6", "#b9bcbf", "#1a1b1d", "#6d7175", "#7c1d1c", "#1f3350"], bus=["#a3282a", "#d8d5cc", "#2c5f8f", "#2f7a4d", "#c9a13a"],
             cng=["#1f6b3a"], rickshaw=["#2f5fa0", "#a32c33", "#2f7f55", "#c98a2b"], coach=["#1d5a3c"], container=["#8c3b2a", "#2f5b86", "#3f6b4d", "#a8662f", "#8a8d8c"])
CUBE = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])


def srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055)


# ---------- geometry
def triangles(D, key, keep):
    """Triangles of the faces that `keep` accepts (x, y of the first corner, source number): corners, face number, corner number."""
    v, loops, starts, src = (D[f"{key}.{k}"] for k in ("v", "loops", "starts", "src"))
    count = np.diff(np.r_[starts, len(loops)])
    face = np.flatnonzero(keep(v[loops[starts]], src))
    corner = [np.zeros((0, 3), int)]
    for n in (3, 4):
        s = starts[face[count[face] == n]]
        corner += [s[:, None] + np.array(t) for t in ((0, 1, 2), (0, 2, 3))[:n - 2]]
    for f in face[count[face] > 4]:  # flat roofs with many corners
        at = np.arange(starts[f], starts[f] + count[f])
        p = v[loops[at]]
        up = np.cross(p, np.roll(p, -1, 0)).sum(0)[2] > 0
        name = {tuple(q): i for q, i in zip(p[:, :2].tolist(), at)}
        flat = shapely.make_valid(shapely.Polygon(p[:, :2]))
        for t in shapely.get_parts(shapely.constrained_delaunay_triangles(flat)):
            ids = [name.get(q) for q in t.exterior.coords[:3]]
            if None not in ids:
                turn = shapely.is_ccw(t.exterior) == up
                corner.append(np.array([ids if turn else ids[::-1]]))
    corner = np.concatenate(corner)
    return v[loops[corner]].astype("f8"), np.searchsorted(starts, corner[:, 0], "right") - 1, corner


def boxes(lo, hi, at, turn):
    """One box per place: triangles (n * 12, 3, 3)."""
    x, y, z = np.array([lo, hi]).T
    c = np.array([[x[i], y[j], z[k]] for k in (0, 1) for i, j in ((0, 0), (1, 0), (1, 1), (0, 1))])
    cos, sin = np.cos(turn)[:, None], np.sin(turn)[:, None]
    p = np.stack([c[:, 0] * cos - c[:, 1] * sin, c[:, 0] * sin + c[:, 1] * cos, np.broadcast_to(c[:, 2], (len(at), 8))], 2) + at[:, None]
    return p[:, CUBE].reshape(-1, 3, 3)


def side_view(tri):
    """Texture position of each corner, seen along the axis the triangle faces most."""
    axis = np.abs(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])).argmax(1)
    return np.take_along_axis(tri, np.array([[1, 2], [0, 2], [0, 1]])[axis][:, None].repeat(3, 1), 2)


def ball(rough, rng):
    """A lumpy sphere of 80 triangles: points on the unit sphere, triangles."""
    g = (1 + 5 ** .5) / 2
    v = np.array([[a, b, 0] for a in (-1, 1) for b in (-g, g)] + [[0, a, b] for a in (-1, 1) for b in (-g, g)] + [[b, 0, a] for a in (-1, 1) for b in (-g, g)])
    v /= np.linalg.norm(v, axis=1)[:, None]
    near = lambda i, j: np.linalg.norm(v[i] - v[j]) < 1.1
    f = [(i, j, k) for i in range(12) for j in range(i) for k in range(j) if near(i, j) and near(j, k) and near(i, k)]
    points, faces = v.tolist(), []
    index = {}
    def mid(i, j):
        key = (min(i, j), max(i, j))
        if key not in index:
            m = v[i] + v[j]
            index[key] = len(points)
            points.append((m / np.linalg.norm(m)).tolist())
        return index[key]
    for i, j, k in f:
        if np.linalg.det(v[[i, j, k]]) < 0:
            i, j = j, i
        a, b, c = mid(i, j), mid(j, k), mid(k, i)
        faces += [(i, a, c), (a, j, b), (c, b, k), (a, b, c)]
    points = np.array(points)
    return points * rng.uniform(1 - rough, 1 + rough, (len(points), 1)), np.array(faces)


# ---------- textures: 8 x 8 bays and storeys, tiling
def facade(colour, framed, rng, cell=128):
    n = cell * 8
    g = (np.arange(n) + .5) / cell
    u, v = np.meshgrid(g, g[::-1])  # image rows run down, storeys up
    fu, fv, iu, iv = u % 1, v % 1, u.astype(int), v.astype(int)
    within = lambda x, lo, hi: (x > lo) & (x < hi)
    balcony, lit = (rng.random(8) > .66)[iu], rng.random((8, 8))[iv, iu]
    width = .17 + .12 * rng.random()
    window = within(fu, width, 1 - width) & within(fv, .34, .80) & ~balcony
    recess = within(fu, .06, .94) & within(fv, .38, .93) & balcony
    c = np.broadcast_to(colour, (n, n, 3)).copy()
    if framed:  # brick or bare wall between concrete columns and beams
        c[(fv < .11) | (fu < .06) | (fu > .94)] = (.27, .25, .23)
    streak = ndimage.zoom(noise((n // 8, n // 8), (12, 2), rng), 8, order=1, mode="grid-wrap", grid_mode=True)
    c *= 1 - .35 * streak[..., None]
    c[window] = np.where(lit[window, None] > .72, (.20, .18, .15), (.018, .024, .030))
    c[window & within(fu, .485, .515)] = .3
    c[recess] = (.035, .032, .030) + lit[recess, None] * (.095, .078, .06)
    c[recess & (fv < .55) & (u * 11 % 1 > .45)] = (.22, .20, .18)
    c[within(fv, .30, .34) & within(fu, width - .03, 1.03 - width) & ~balcony] *= 1.25  # window sill
    return c


def curtain_wall(colour, rng, cell=128):
    n = cell * 8
    g = (np.arange(n) + .5) / cell
    u, v = np.meshgrid(g * 2, g[::-1])
    fu, fv = u % 1, v % 1
    c = colour * (1 - .5 * rng.random((8, 16))[v.astype(int), u.astype(int)][..., None]) + .01
    c[fv < .24] = (colour + (.10, .11, .12)) / 2
    c[(fu < .07) | (fv < .06)] = (.35, .36, .37)
    return c


def noise(shape, sigma, rng, lo=0.0, hi=1.0):
    a = ndimage.gaussian_filter(rng.random(shape, "f4"), sigma, mode="wrap")
    a = (a - a.mean()) / (a.std() * 4) + .5
    return lo + (hi - lo) * np.clip(a, 0, 1)


def stained(colour, rng, n=512, amount=.35):
    return np.asarray(colour) * (1 - amount * noise((n, n), 40, rng) - .12 * noise((n, n), 1, rng))[..., None]


def groups(colours, k):
    """At most k typical colours, and which one each row gets."""
    from sklearn.cluster import KMeans
    known = np.unique(colours.round(3), axis=0)
    fit = KMeans(min(k, len(known)), n_init=4, random_state=5).fit(colours)
    return fit.cluster_centers_, fit.labels_


# ---------- files
class Mesh:
    """Collects triangles per material and writes one binary glTF file."""

    def __init__(self):
        self.parts, self.materials = {}, {}

    def material(self, name, colour=None, image=None, roughness=.9, metallic=0.0):
        brighter = lambda c: None if c is None else np.asarray(c) * 1.5  # Gazebo has no exposure setting
        self.materials[name] = (brighter(colour), brighter(image), roughness, metallic)

    def add(self, name, tri, uv=None, normal=None):
        if not len(tri):
            return
        if normal is None:
            normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            normal = np.repeat((normal / np.maximum(np.linalg.norm(normal, axis=1), 1e-9)[:, None])[:, None], 3, 1)
        uv = np.zeros((len(tri), 3, 2)) if uv is None else uv
        self.parts.setdefault(name, []).append(np.concatenate([tri, normal, uv], 2).reshape(-1, 8))

    def count(self):
        return sum(len(a) for p in self.parts.values() for a in p) // 3

    def write(self, path):
        import io
        blob, views, access, prims, mats, images = bytearray(), [], [], [], [], []

        def store(data, target=None):
            views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), **({"target": target} if target else {})})
            blob.extend(data)
            blob.extend(b"\0" * (-len(blob) % 4))
            return len(views) - 1

        def accessor(a, kind, component, target, **more):
            access.append({"bufferView": store(a.tobytes(), target), "componentType": component, "count": len(a), "type": kind, **more})
            return len(access) - 1

        for name, chunks in self.parts.items():
            rows, index = np.unique(np.concatenate(chunks).round(4).astype("f4"), axis=0, return_inverse=True)
            p = rows[:, [0, 2, 1]] * np.array([1, 1, -1], "f4")  # glTF has y up
            q = rows[:, [3, 5, 4]] * np.array([1, 1, -1], "f4")
            attr = {"POSITION": accessor(p, "VEC3", 5126, 34962, min=p.min(0).tolist(), max=p.max(0).tolist()),
                    "NORMAL": accessor(q, "VEC3", 5126, 34962), "TEXCOORD_0": accessor(rows[:, 6:], "VEC2", 5126, 34962)}
            prims.append({"attributes": attr, "indices": accessor(index.ravel().astype("u4"), "SCALAR", 5125, 34963), "material": len(mats)})
            colour, image, roughness, metallic = self.materials[name]
            pbr = {"roughnessFactor": roughness, "metallicFactor": metallic}
            if image is None:
                pbr["baseColorFactor"] = [*np.clip(colour, 0, 1).tolist(), 1]
            else:
                out = io.BytesIO()
                Image.fromarray((srgb(image) * 255).astype("u1")).save(out, "JPEG", quality=88)
                images.append({"bufferView": store(out.getvalue()), "mimeType": "image/jpeg", "name": name})
                pbr["baseColorTexture"] = {"index": len(images) - 1}
            mats.append({"name": name, "pbrMetallicRoughness": pbr})
        doc = {"asset": {"version": "2.0", "generator": "blender-cli dhaka/simulator.py"}, "scene": 0, "scenes": [{"nodes": list(range(len(prims)))}],
               "nodes": [{"mesh": i, "name": m["name"]} for i, m in enumerate(mats)],
               "meshes": [{"primitives": [p], "name": m["name"]} for p, m in zip(prims, mats)], "materials": mats, "accessors": access, "bufferViews": views,
               "buffers": [{"byteLength": len(blob)}]}
        if images:
            doc |= {"images": images, "textures": [{"source": i, "sampler": 0} for i in range(len(images))],
                    "samplers": [{"wrapS": 10497, "wrapT": 10497, "magFilter": 9729, "minFilter": 9987}]}
        text = json.dumps(doc, separators=(",", ":")).encode()
        text += b" " * (-len(text) % 4)
        with open(path, "wb") as f:
            f.write(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(blob)) + struct.pack("<II", len(text), 0x4E4F534A) + text)
            f.write(struct.pack("<II", len(blob), 0x004E4942) + blob)


def write_stl(path, tri):
    a = np.zeros(len(tri), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    a["n"], a["v"] = n / np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None], tri
    Path(path).write_bytes(b"dhaka".ljust(80) + struct.pack("<I", len(tri)) + a.tobytes())


def start_place(solid, inside, centre):
    """Open ground near the centre: x, y and the clear radius around it, on a 1 m grid of the square."""
    x0, y0, x1, y1 = inside.bounds
    w, h = int(x1 - x0), int(y1 - y0)
    im = Image.new("1", (w, h))
    draw = ImageDraw.Draw(im)
    for t in solid[..., :2]:
        draw.polygon([(x - x0, y1 - y) for x, y in t], fill=1, outline=1)
    room = ndimage.distance_transform_edt(~np.asarray(im))
    yy, xx = np.mgrid[:h, :w] + .5
    away = np.hypot(xx + x0 - centre[0], y1 - yy - centre[1])
    i, j = np.unravel_index(np.argmax(np.minimum(room, 14) - away / 40), room.shape)
    return x0 + j + .5, y1 - i - .5, float(room[i, j])


def paint_ground(D, box, pixels, rng):
    """The ground plan seen from above, linear colours."""
    x0, y0, x1, y1 = box
    n, k = pixels, pixels / (x1 - x0)
    rgb, (a, b, c, d) = D["truecolour"], D["ndvi_bounds"]
    res = (c - a) / rgb.shape[1]
    at = (np.arange(n) + .5) / k
    real = np.stack([ndimage.map_coordinates(rgb[..., i], np.meshgrid((d - y1 + at[::8]) / res - .5, (x0 + at[::8] - a) / res - .5, indexing="ij"), order=1) for i in range(3)], 2)
    real = np.where(real <= .04045, real / 12.92, ((real + .055) / 1.055) ** 2.4)
    real = real.mean(2, keepdims=True) * .35 + real * .65
    real = (.26 * (1 - np.exp(-real * 1.55 / .26))) * .75 + np.array([.24, .205, .165]) * .25
    base = Image.fromarray((srgb(real) * 255).astype("u1")).resize((n, n), Image.BICUBIC)
    draw = ImageDraw.Draw(base)
    kinds = Image.new("L", (n // 2, n // 2), 1)  # what the ground is, for pointcloud.py: 1 ground, 2 road, 8 water
    mark = ImageDraw.Draw(kinds)
    for key, colour in PAINTED.items():
        if f"{key}.v" in D:
            tri = triangles(D, key, lambda p, s: (p[:, 0] > x0 - 60) & (p[:, 0] < x1 + 60) & (p[:, 1] > y0 - 60) & (p[:, 1] < y1 + 60))[0]
            fill = tuple((srgb(np.array(colour)) * 255).astype(int).tolist())
            for t in tri[..., :2]:
                at = [((x - x0) * k, (y1 - y) * k) for x, y in t]
                draw.polygon(at, fill=fill)
                mark.polygon([(x / 2, y / 2) for x, y in at], fill={"street": 2, "road": 2, "avenue": 2, "marking": 2, "lake": 8, "river": 8}.get(key, 1))
    out = np.asarray(base).astype("f4")
    stain = ndimage.zoom(noise((n // 16, n // 16), 6, rng, .80, 1.12), 16, order=1)[:n, :n]
    out *= stain[..., None]
    for i in range(0, n, 1024):  # grain, in strips to save memory
        out[i:i + 1024] *= rng.uniform(.93, 1.07, (len(out[i:i + 1024]), n, 1)).astype("f4")
    out = np.clip(out, 0, 255) / 255
    return np.where(out <= .04045, out / 12.92, ((out + .055) / 1.055) ** 2.4), kinds


MODEL = """<?xml version="1.0"?>
<sdf version="1.9">
  <model name="{name}">
    <static>true</static>
    <link name="city">
{visuals}
      <collision name="ground"><geometry><plane><normal>0 0 1</normal><size>4000 4000</size></plane></geometry></collision>
{collisions}
    </link>
  </model>
</sdf>
"""
WORLD = """<?xml version="1.0"?>
<!-- {title}. Home for ArduPilot: {lat:.7f},{lon:.7f},{alt},0 -->
<sdf version="1.9">
  <world name="{world}">
    <physics name="1ms" type="ignore"><max_step_size>0.001</max_step_size><real_time_factor>1.0</real_time_factor></physics>
    <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
    <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"><render_engine>ogre2</render_engine></plugin>
    <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
    <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
    <plugin filename="gz-sim-imu-system" name="gz::sim::systems::Imu"/>
    <plugin filename="gz-sim-navsat-system" name="gz::sim::systems::NavSat"/>
    <scene><ambient>0.62 0.66 0.72</ambient><background>0.66 0.74 0.82</background><sky/><grid>false</grid></scene>
    <spherical_coordinates>
      <surface_model>EARTH_WGS84</surface_model><world_frame_orientation>ENU</world_frame_orientation>
      <latitude_deg>{lat:.8f}</latitude_deg><longitude_deg>{lon:.8f}</longitude_deg><elevation>{alt}</elevation><heading_deg>0</heading_deg>
    </spherical_coordinates>
    <light type="directional" name="sun">
      <intensity>1.5</intensity><cast_shadows>true</cast_shadows><pose>0 0 300 0 0 0</pose><diffuse>1 0.95 0.86 1</diffuse><specular>0.3 0.3 0.3 1</specular><direction>0.64 0.50 -0.59</direction>
    </light>
    <include><uri>model://{name}</uri></include>
{drone}  </world>
</sdf>
"""
DRONE = """    <include><uri>model://{model}</uri><name>drone</name><pose degrees="true">0 0 0.195 0 0 90</pose></include>
"""
LIDAR = """    <!-- 32 beams, 10 turns a second, on top of the drone; delete the model and the joint to fly without it -->
    <model name="lidar">
      <pose degrees="true">0 0 0.345 0 0 90</pose>
      <link name="link">
        <inertial><mass>0.05</mass><inertia><ixx>0.00002</ixx><iyy>0.00002</iyy><izz>0.00002</izz></inertia></inertial>
        <visual name="case"><geometry><cylinder><radius>0.035</radius><length>0.05</length></cylinder></geometry><material><diffuse>0.1 0.1 0.1 1</diffuse></material></visual>
        <sensor name="lidar" type="gpu_lidar">
          <topic>/drone/lidar</topic><gz_frame_id>lidar</gz_frame_id><update_rate>10</update_rate><always_on>1</always_on>
          <lidar>
            <scan>
              <horizontal><samples>1024</samples><min_angle>-3.14159</min_angle><max_angle>3.14159</max_angle></horizontal>
              <vertical><samples>32</samples><min_angle>-0.785398</min_angle><max_angle>0.261799</max_angle></vertical>
            </scan>
            <range><min>0.5</min><max>120</max></range>
            <noise><type>gaussian</type><mean>0</mean><stddev>0.02</stddev></noise>
          </lidar>
        </sensor>
      </link>
    </model>
    <joint name="lidar_mount" type="fixed"><parent>drone::iris_with_standoffs::base_link</parent><child>lidar::link</child></joint>
"""
CREDIT = ("Map data: OpenStreetMap contributors (ODbL) and Overture Maps Foundation. Building outlines: Google Open Buildings v3 (CC BY 4.0). "
          "Pole and street light positions: Mapillary (CC BY-SA 4.0). Contains modified Copernicus Sentinel data 2025. See ATTRIBUTION.md for the full credits.")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("view", choices=[k for k, v in CFG["views"].items() if v["crop"] == "east" and k != "east"])
    a.add_argument("--size", type=int, default=1000, help="side of the square in metres")
    a.add_argument("--drone", default="iris_with_gimbal", help="model of ardupilot_gazebo to start with, or none")
    a.add_argument("--no-trees", action="store_true", help="for slow computers")
    a = a.parse_args()
    cx, cy = CFG["views"][a.view]["center"]
    half = a.size / 2
    square = shapely.box(cx - half, cy - half, cx + half, cy + half)
    rng, wanted = np.random.default_rng(11), ("building", "roofbox", "ledge", "plain", "first", "photo", "truecolour", "ndvi_bounds", "crown", "pole", "tank", *VEHICLES, *PAINTED, *SOLID)
    file = np.load(HERE / "data/east_refined.npz")
    D = {k: file[k] if k != "photo" else True for k in file.files if k.split(".")[0] in wanted}
    wall, roof, brick, bare, curtain, tin = all_looks(D, rng)
    here = lambda p: (np.abs(p[:, 0] - cx) < half) & (np.abs(p[:, 1] - cy) < half)
    ours = here(D["building.xy"])
    out, solid = Mesh(), {"buildings": [], "trees": [], "vehicles": []}

    # buildings
    b = np.flatnonzero(ours)
    framed = (brick | bare) & ~curtain
    label = np.full(len(ours), -1)
    mats, tints = [], []
    for kind, mask, k in (("plaster", ~framed & ~curtain, 12), ("brick", framed, 6), ("glass", curtain, 5)):
        i = b[mask[b]]
        if len(i):
            colours, which = groups(wall[i], k)
            label[i] = which + len(mats)
            for j, c in enumerate(colours):
                mats.append(f"{kind}_{j}"), tints.append(c if kind != "glass" else np.full(3, .31))
                out.material(mats[-1], image=curtain_wall(c, rng) if kind == "glass" else facade(c, kind == "brick", rng), roughness=.25 if kind == "glass" else .85)
                out.material(f"trim_{len(mats) - 1}", colour=tints[-1] * .92)
    roofs, which = groups(roof[b], 12)
    cover = np.full(len(ours), -1)
    cover[b] = which
    for j, c in enumerate(roofs):
        out.material(f"roof_{j}", image=stained(c, rng))
    tri, face, corner = triangles(D, "building", lambda p, s: ours[s])
    src, top = D["building.src"][face], D["building.roof"][face]
    shift = rng.integers(0, 8, (len(ours), 2))
    uv = (D["building.uv"][corner] + shift[src][:, None]) / 8 * [1, -1]
    for j, name in enumerate(mats):
        s = ~top & (label[src] == j)
        out.add(name, tri[s], uv[s])
    for j in range(len(roofs)):
        s = top & (cover[src] == j)
        out.add(f"roof_{j}", tri[s], tri[s][..., :2] / 12)
    solid["buildings"].append(tri)
    for key in ("roofbox", "ledge"):
        tri, face, _ = triangles(D, key, lambda p, s: ours[s])
        for j in range(len(mats)):
            out.add(f"trim_{j}", tri[label[D[f"{key}.src"][face]] == j])
        if key == "roofbox":
            solid["buildings"].append(tri)
    near = lambda k: here(D[k])
    tank = D["tank.p"][near("tank.p")]
    for j, c in enumerate(("#16171a", "#2d5f9a", "#c9c7c0")):
        out.material(f"tank_{j}", colour=linear(c), roughness=.5)
        for turn in (0, np.pi / 4):  # two crossed boxes read as a round tank
            out.add(f"tank_{j}", boxes((-.52, -.52, 0), (.52, .52, 1.8), tank[j::3], np.full(len(tank[j::3]), turn)))
    solid["buildings"].append(boxes((-.55, -.55, 0), (.55, .55, 1.8), tank, np.zeros(len(tank))))

    # flyovers, metro, landmarks
    for key, colour in SOLID.items():
        if f"{key}.v" in D:
            tri = triangles(D, key, lambda p, s: here(p))[0]
            out.material(key, colour=np.array(colour), roughness=.3 if key in ("lm_glass", "lm_pv", "lm_pool") else .85)
            out.add(key, tri)
            solid["buildings"].append(tri)

    # vehicles, containers and trains stand still
    out.material("glass", colour=(.012, .015, .018), roughness=.2), out.material("tyre", colour=(.012, .012, .012))
    for kind, shapes in VEHICLES.items():
        if f"{kind}.p" not in D:
            continue
        s = near(f"{kind}.p")
        at, turn, coat = D[f"{kind}.p"][s].astype("f8"), D[f"{kind}.turn"][s], rng.integers(0, len(COATS[kind]), s.sum())
        for j, c in enumerate(COATS[kind]):
            out.material(f"{kind}_{j}", colour=linear(c), roughness=.4)
            for lo, hi, mat in shapes:
                q = coat == j
                out.add(f"{kind}_{j}" if mat == "paint" else mat, boxes(lo, hi, at[q], turn[q]))
        lo, hi = np.min([x[0] for x in shapes], 0), np.max([x[1] for x in shapes], 0)
        solid["vehicles"].append(boxes(lo, hi, at, turn))

    # poles, then trees
    pole = D["pole.xy"][near("pole.xy")]
    lamp, turn, at = D["pole.lamp"][near("pole.xy")], rng.random(len(pole)) * 6.28, np.column_stack([pole, np.zeros(len(pole))])
    out.material("pole", colour=(.30, .29, .27))
    for lo, hi, s in (((-.13, -.13, 0), (.13, .13, 8.6), lamp | True), ((0, -.05, 8.4), (2.0, .05, 8.55), lamp), ((-.95, -.06, 7.7), (.95, .06, 7.85), ~lamp)):
        t = boxes(lo, hi, at[s], turn[s])
        out.add("pole", t), solid["trees"].append(t)
    crown = D["crown"][near("crown")].astype("f8")
    if not a.no_trees and len(crown):
        out.material("bark", colour=(.09, .065, .045))
        at, turn = np.column_stack([crown[:, :2], np.zeros(len(crown))]), rng.random(len(crown)) * 6.28
        trunk = boxes((-.14, -.14, 0), (.14, .14, 3.2), at, turn)
        out.add("bark", trunk), solid["trees"].append(trunk)
        diamond = np.array([[1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]])[[[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4], [1, 0, 5], [2, 1, 5], [3, 2, 5], [0, 3, 5]]]
        size = np.column_stack([crown[:, 2], crown[:, 2], crown[:, 3] * .36])
        middle = np.column_stack([crown[:, :2], crown[:, 3] * .64])
        solid["trees"].append((diamond[None] * size[:, None, None] + middle[:, None, None]).reshape(-1, 3, 3))
        for j, c in enumerate(("#3a5a28", "#4a6b2c", "#2f4a1d", "#5b7434")):
            leaf = linear(c) * noise((512, 512), 7, rng, .15, 1.95)[..., None] * rng.uniform(.75, 1.25, (512, 512, 1))
            out.material(f"leaf_{j}", image=leaf, roughness=.95)
            p, f = ball(.22, rng)
            s = np.arange(j, len(crown), 4)
            cos, sin = np.cos(turn[s])[:, None], np.sin(turn[s])[:, None]
            q = np.stack([p[:, 0] * cos - p[:, 1] * sin, p[:, 0] * sin + p[:, 1] * cos, np.broadcast_to(p[:, 2], (len(s), len(p)))], 2)
            normal = q / np.linalg.norm(q, axis=2)[..., None]
            t = (q * size[s][:, None] * 1.08 + middle[s][:, None])[:, f].reshape(-1, 3, 3)
            out.add(f"leaf_{j}", t, side_view(t) / 4, normal[:, f].reshape(-1, 3, 3))

    # ground: four pictures, 12 cm per pixel for 1 km
    n = 8192
    ground, kinds = paint_ground(D, square.bounds, n, rng)
    m, side = n // 2, a.size / 2
    for i in range(2):
        for j in range(2):
            x, y = cx - half + j * side, cy + half - (i + 1) * side
            q = np.array([[x, y, GROUND], [x + side, y, GROUND], [x + side, y + side, GROUND], [x, y + side, GROUND]])
            out.material(f"ground_{i}{j}", image=ground[i * m:(i + 1) * m, j * m:(j + 1) * m], roughness=.95)
            out.add(f"ground_{i}{j}", q[[[0, 1, 2], [0, 2, 3]]], np.array([[0, 1], [1, 1], [1, 0], [0, 0.]])[[[0, 1, 2], [0, 2, 3]]])
    out.material("beyond", colour=ground[::16, ::16].mean((0, 1)))
    q = np.array([[cx + 2000 * i, cy + 2000 * j, GROUND - .25] for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    out.add("beyond", q[[[0, 1, 2], [0, 2, 3]]])

    # move everything to the start place, with true north up
    solid = {k: np.concatenate(v) for k, v in solid.items() if v}
    sx, sy, room = start_place(np.concatenate(list(solid.values())), square, (cx, cy))
    e, no = CFG["origin"]
    lon, lat = Transformer.from_crs(CFG["crs"], "EPSG:4326", always_xy=True).transform(sx + e, sy + no)
    flat = Transformer.from_crs(CFG["crs"], CRS.from_proj4(f"+proj=tmerc +lat_0={lat:.10f} +lon_0={lon:.10f} +k=1 +ellps=WGS84 +units=m"), always_xy=True)
    # over 1 km the map projection is a turn and a scale: take both from two points
    (x0, x1, x2), (y0, y1, y2) = flat.transform(np.array([0, 1000, 0]) + sx + e, np.array([0, 0, 1000]) + sy + no)
    turn = np.array([[x1 - x0, x2 - x0], [y1 - y0, y2 - y0]]) / 1000
    def place(p):
        q = p.copy()
        q[..., :2] = (p[..., :2] - (sx, sy)) @ turn.T
        q[..., 2] -= GROUND
        return q
    for name, chunks in out.parts.items():
        c = np.concatenate(chunks)
        c[:, :3] = place(c[:, :3])
        c[:, 3:5] = c[:, 3:5] @ turn.T
        out.parts[name] = [c]

    name = f"dhaka_{a.view}"
    root = HERE / "out/gazebo" / name
    model = root / "models" / name
    (model / "meshes").mkdir(parents=True, exist_ok=True), (root / "worlds").mkdir(exist_ok=True)
    out.write(model / "meshes/city.glb")
    # glTF has y up and Gazebo leaves it so: the visual is turned upright here
    kinds.save(model / "meshes/ground_kinds.png")
    visual = '      <visual name="city"><pose degrees="true">0 0 0 90 0 0</pose><geometry><mesh><uri>model://{0}/meshes/city.glb</uri></mesh></geometry></visual>'.format(name)
    hits = []
    for key, t in solid.items():
        write_stl(model / f"meshes/{key}.stl", place(t))
        hits.append(f'      <collision name="{key}"><geometry><mesh><uri>model://{name}/meshes/{key}.stl</uri></mesh></geometry></collision>')
    (model / "model.sdf").write_text(MODEL.format(name=name, visuals=visual, collisions="\n".join(hits)))
    (model / "model.config").write_text(f'<?xml version="1.0"?>\n<model>\n  <name>{name}</name>\n  <version>1.0</version>\n  <sdf version="1.9">model.sdf</sdf>\n'
                                        f"  <description>{a.size} m square of {a.view.capitalize()}, Dhaka. {CREDIT}</description>\n</model>\n")
    drone = "" if a.drone == "none" else DRONE.format(model=a.drone) + (LIDAR if a.drone == "iris_with_gimbal" else "")
    (root / "worlds" / f"{a.view}.sdf").write_text(WORLD.format(title=f"{a.view.capitalize()}, Dhaka", world=a.view, name=name, drone=drone, lat=lat, lon=lon, alt=8))
    (root / "home.txt").write_text(f"{lat:.7f},{lon:.7f},8,0\n")
    (root / "ATTRIBUTION.md").write_text((HERE / "ATTRIBUTION.md").read_text())
    for f in (HERE / "gazebo").glob("*.*"):
        text = f.read_text().replace("motijheel", a.view).replace("Motijheel", a.view.capitalize())
        (root / f.name).write_text(text.replace("--test ~/dhaka_khilgaon", "--test ~/dhaka_motijheel") if a.view == "khilgaon" else text)
    print(json.dumps({"view": a.view, "home": [round(lat, 7), round(lon, 7)], "start": [sx, sy], "clear_radius_m": round(room, 1), "buildings": int(ours.sum()),
                      "trees": 0 if a.no_trees else len(crown), "visual_triangles": out.count(), "collision_triangles": sum(map(len, solid.values())), "materials": len(out.parts),
                      "glb_mb": round((model / "meshes/city.glb").stat().st_size / 1e6, 1)}))


if __name__ == "__main__":
    main()
