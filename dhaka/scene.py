"""Build a realistic, render-ready Blender scene from data/<crop>.npz.

With "refined": true in the job it loads data/<crop>_refined.npz, with the corrections of refine.py and refine_city.py.
Run through blender-cli (see draw.sh):
  DHAKA_JOB='{"root":"/path/to/dhaka","crop":"east"}' blender-cli run scene.py --save out/dhaka.blend
The scene holds every view of that crop in config.json: one camera and one timeline frame each, in config order.
A view has center [local x,y in metres], distance, look (compass heading), pitch, lens and haze (metres).
"""
import json, math, os
import bpy, bmesh
import numpy as np
from mathutils import Matrix, Vector

ASK = json.loads(os.environ["DHAKA_JOB"])
ROOT = ASK["root"]
CFG = json.load(open(f"{ROOT}/config.json"))
JOB = {"sun_azimuth": 232, "sun_elevation": 36, "exposure": .45, "res": [1600, 1000],
       **ASK}
VIEWS = {k: {"lens": 30, "haze": 9000, **v} for k, v in CFG["views"].items() if v["crop"] == JOB["crop"]}
D = np.load(f"{ROOT}/data/{JOB['crop']}{'_refined' if JOB.get('refined') else ''}.npz")
PHOTO = "photo" in D
CLASSES = ["low", "mid", "tower", "commercial", "civic", "education", "religious", "industrial", "transit"]
rng = np.random.default_rng(11)
scene = bpy.context.scene
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)


def linear(h):
    c = np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)]) / 255
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def link(name, data):
    o = bpy.data.objects.new(name, data)
    scene.collection.objects.link(o)
    return o


# ---------- a small helper for shader nodes
class Shader:
    """Wraps one material. Values may be numbers, colours or node outputs."""

    def __init__(self, name, roughness=.85, specular=.3):
        self.m = bpy.data.materials.new(name)
        self.m.use_nodes = True
        self.t = self.m.node_tree
        self.b = self.t.nodes["Principled BSDF"]
        self.set(Roughness=roughness, **{"Specular IOR Level": specular})

    def wire(self, value, socket):
        if hasattr(value, "is_output"):
            self.t.links.new(value, socket)
        elif isinstance(value, (tuple, list, np.ndarray)):
            v = [float(x) for x in value]
            socket.default_value = (*v[:3], 1) if socket.type == "RGBA" else v[:3]
        else:
            socket.default_value = (value,) * 3 + (1,) if socket.type == "RGBA" else value

    def set(self, **inputs):
        for k, v in inputs.items():
            self.wire(v, self.b.inputs[k])

    def node(self, kind, out=0, props=None, **inputs):
        n = self.t.nodes.new("ShaderNode" + kind)
        for k, v in (props or {}).items():
            setattr(n, k, v)
        for k, v in inputs.items():
            self.wire(v, n.inputs[k.replace("_", " ")])
        return n.outputs[out]

    def f(self, op, a, b=0.0, c=0.0):
        n = self.t.nodes.new("ShaderNodeMath")
        n.operation = op
        for x, s in zip((a, b, c), n.inputs):
            self.wire(x, s)
        return n.outputs[0]

    def mul(self, *v):
        r = v[0]
        for x in v[1:]:
            r = self.f("MULTIPLY", r, x)
        return r

    def within(self, x, lo, hi):
        return self.mul(self.f("GREATER_THAN", x, lo), self.f("LESS_THAN", x, hi))

    def inv(self, x):
        return self.f("SUBTRACT", 1.0, x)

    def mix(self, fac, a, b, blend="MIX"):
        n = self.t.nodes.new("ShaderNodeMix")
        n.data_type, n.blend_type = "RGBA", blend
        ins = {(s.name, s.type): s for s in n.inputs}
        self.wire(fac, ins["Factor", "VALUE"]), self.wire(a, ins["A", "RGBA"]), self.wire(b, ins["B", "RGBA"])
        return next(s for s in n.outputs if s.type == "RGBA")

    def noise(self, vector, scale, detail=3.0, lo=0.0, hi=1.0):
        n = self.node("TexNoise", "Fac" if "Fac" in bpy.types.ShaderNodeTexNoise.bl_rna.properties else 0, Vector=vector, Scale=scale, Detail=detail)
        return self.node("MapRange", 0, Value=n, From_Min=.35, From_Max=.65, To_Min=lo, To_Max=hi)

    def random(self, *xyz):
        v = self.node("CombineXYZ", 0, **dict(zip("XYZ", xyz)))
        return self.node("TexWhiteNoise", "Value", {"noise_dimensions": "3D"}, Vector=v)

    def attribute(self, name, out="Color"):
        return self.node("Attribute", out, {"attribute_name": name})

    def position(self):
        return self.node("TexCoord", "Object")

    def bump(self, height, distance, strength=1.0):
        self.set(Normal=self.node("Bump", 0, Height=height, Distance=distance, Strength=strength))

    def hazy(self):
        """Distance haze seen by the camera only. Returns the finished material."""
        out = next(n for n in self.t.nodes if n.type == "OUTPUT_MATERIAL")
        surface = out.inputs["Surface"].links[0].from_socket
        far = self.node("CameraData", "View Distance")
        reach = self.node("Attribute", "Fac", {"attribute_type": "VIEW_LAYER", "attribute_name": "haze"})  # set per view
        veil = self.inv(self.f("EXPONENT", self.f("DIVIDE", far, self.f("MULTIPLY", reach, -1.0))))
        veil = self.mul(veil, self.node("LightPath", "Is Camera Ray"))
        glow = self.node("Emission", 0, Color=HAZE, Strength=1.0)
        n = self.t.nodes.new("ShaderNodeMixShader")
        self.wire(veil, n.inputs[0]), self.t.links.new(surface, n.inputs[1]), self.t.links.new(glow, n.inputs[2])
        self.t.links.new(n.outputs[0], out.inputs["Surface"])
        return self.m


HAZE = (.40, .46, .53)


def wall_material():
    s = Shader("wall", .85, .25)
    uv = s.node("SeparateXYZ", 0, Vector=s.node("UVMap", 0, {"uv_map": "facade"}))
    sep = uv.node
    u, v = sep.outputs["X"], sep.outputs["Y"]
    fu, fv, iu, iv = s.f("FRACT", u), s.f("FRACT", v), s.f("FLOOR", u), s.f("FLOOR", v)
    seed, kind = s.attribute("seed", "Fac"), s.attribute("brick", "Fac")
    k = s.mul(seed, 977.0)
    column, cell = s.random(iu, k, 3.0), s.random(iu, iv, k)
    balcony = s.f("GREATER_THAN", column, .66)
    width = s.f("ADD", .17, s.mul(s.random(k, 5.0, 1.0), .12))
    window = s.mul(s.within(fu, width, s.inv(width)), s.within(fv, .34, .80), s.inv(balcony))
    recess = s.mul(s.within(fu, .06, .94), s.within(fv, .38, .93), balcony)
    # plaster, or bare brick held in a concrete frame
    pos = s.position()
    streak = s.noise(s.node("Mapping", 0, Vector=pos, Scale=(1, 1, .12)), .55, 4.0, 0, 1)
    patch = s.noise(pos, .09, 3.0, .72, 1.08)
    tint = s.attribute("tint")
    frame = s.f("MAXIMUM", s.f("LESS_THAN", fv, .11), s.f("MAXIMUM", s.f("LESS_THAN", fu, .06), s.f("GREATER_THAN", fu, .94)))
    base = s.mix(s.mul(kind, frame), tint, (.27, .25, .23))
    base = s.mix(s.mul(streak, .55), base, s.mix(1.0, base, (.42, .39, .36), "MULTIPLY"))
    base = s.mix(1.0, base, patch, "MULTIPLY")
    glass = s.mix(s.f("GREATER_THAN", cell, .72), (.018, .024, .030), (.20, .18, .15))
    mullion = s.mul(window, s.within(fu, .485, .515))
    color = s.mix(window, base, glass)
    color = s.mix(mullion, color, (.30, .30, .30))
    rail = s.mul(recess, s.f("LESS_THAN", fv, .55), s.f("GREATER_THAN", s.f("FRACT", s.mul(u, 11.0)), .45))
    color = s.mix(recess, color, s.mix(cell, (.035, .032, .030), (.13, .11, .09)))
    color = s.mix(rail, color, (.22, .20, .18))
    s.set(**{"Base Color": color, "Roughness": s.f("SUBTRACT", .85, s.mul(window, .72)), "Specular IOR Level": s.f("ADD", .2, s.mul(window, .4))})
    s.bump(s.inv(s.f("ADD", window, s.mul(recess, 1.6))), .25, .8)
    return s.hazy()


def curtain_wall_material():
    s = Shader("curtain_wall", .07, .9)
    sep = s.node("SeparateXYZ", 0, Vector=s.node("UVMap", 0, {"uv_map": "facade"})).node
    u, v = s.mul(sep.outputs["X"], 2.0), sep.outputs["Y"]
    fu, fv = s.f("FRACT", u), s.f("FRACT", v)
    cell = s.random(s.f("FLOOR", u), s.f("FLOOR", v), s.mul(s.attribute("seed", "Fac"), 977.0))
    line = s.f("MAXIMUM", s.f("LESS_THAN", fu, .07), s.f("LESS_THAN", fv, .06))
    slab = s.f("LESS_THAN", fv, .24)
    tint = s.attribute("tint")
    color = s.mix(s.mul(cell, .5), tint, (.02, .03, .04))
    color = s.mix(slab, color, s.mix(.5, tint, (.10, .11, .12)))
    color = s.mix(line, color, (.35, .36, .37))
    s.set(**{"Base Color": color, "Roughness": s.f("ADD", .06, s.mul(line, .4)), "Metallic": .25})
    s.bump(s.mul(cell, s.f("ADD", fu, fv)), .02, .35)
    return s.hazy()


def photo_colour(s, bright):
    """The drone photo laid over the ground plan. Returns its colour and 1 inside the refined square."""
    if "drone" not in bpy.data.images:
        a = D["photo"][::-1].astype("f4") / 255  # Blender stores images bottom up
        img = bpy.data.images.new("drone", a.shape[1], a.shape[0])
        img.pixels.foreach_set(np.dstack([a, np.ones(a.shape[:2], "f4")]).ravel())
        img.pack()
    x0, y0, x1, y1 = D["photo_bounds"]
    pos = s.position()
    at = s.node("Mapping", 0, Vector=pos, Location=(-x0 / (x1 - x0), -y0 / (y1 - y0), 0), Scale=(1 / (x1 - x0), 1 / (y1 - y0), 1))
    c = s.mix(1.0, s.node("TexImage", 0, {"image": bpy.data.images["drone"], "extension": "EXTEND"}, Vector=at), (bright,) * 3, "MULTIPLY")
    p = s.node("SeparateXYZ", 0, Vector=pos).node.outputs
    l, b, r, t = D["photo_area"]
    return c, s.mul(s.within(p["X"], l, r), s.within(p["Y"], b, t))


def surface_material(name, color=None, dirt=(.62, .57, .50), scale=.12, amount=.5, roughness=.9, fine=1.7, metallic=0.0, photo=False):
    """Weathered flat surface: colour or per-face tint, broad stains and fine grain."""
    s = Shader(name, roughness, .25)
    base = s.attribute("tint") if color is None else color
    pos = s.position()
    c = s.mix(s.mul(s.noise(pos, scale, 5.0), amount), base, s.mix(1.0, base, dirt, "MULTIPLY"))
    c = s.mix(1.0, c, s.noise(pos, fine, 2.0, .82, 1.14), "MULTIPLY")
    if photo:  # faces marked "seen" show their real roof
        c = s.mix(s.attribute("seen", "Fac"), c, photo_colour(s, .72)[0])
    s.set(**{"Base Color": c, "Metallic": metallic})
    return s.hazy()


def water_material(name, color):
    s = Shader(name, .06, .5)
    pos = s.position()
    s.set(**{"Base Color": s.mix(s.noise(pos, .012, 4.0), color, np.array(color) * 1.7)})
    s.bump(s.f("ADD", s.noise(pos, .35, 4.0), s.noise(pos, 1.6, 2.0)), .05, .30)
    return s.hazy()


def ground_material():
    rgb, (x0, y0, x1, y1) = D["truecolour"], D["ndvi_bounds"]
    c = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)[::-1]
    c = c.mean(2, keepdims=True) * .35 + c * .65  # mute, and hold back glare from bare yards
    c = .26 * (1 - np.exp(-c * 1.55 / .26))
    img = bpy.data.images.new("satellite", rgb.shape[1], rgb.shape[0], float_buffer=True, is_data=True)
    img.pixels.foreach_set(np.dstack([c, np.ones(c.shape[:2])]).astype("f4").ravel())
    img.pack()
    s = Shader("ground", .95, .15)
    pos = s.position()
    at = s.node("Mapping", 0, Vector=pos, Location=(-x0 / (x1 - x0), -y0 / (y1 - y0), 0), Scale=(1 / (x1 - x0), 1 / (y1 - y0), 1))
    sat = s.node("TexImage", 0, {"image": img, "extension": "EXTEND", "interpolation": "Cubic"}, Vector=at)
    c = s.mix(1.0, sat, s.noise(pos, .35, 6.0, .65, 1.3), "MULTIPLY")
    c = s.mix(s.mul(s.noise(pos, .06, 5.0), .45), c, (.24, .205, .165))  # bare, dusty soil
    if PHOTO:
        real, here = photo_colour(s, .55)
        c = s.mix(here, c, real)
    s.set(**{"Base Color": c})
    return s.hazy()


def mesh(key, materials, tint=None, index=None, uv=None, **floats):
    v, loops, starts = (D[f"{key}.{k}"] for k in ("v", "loops", "starts"))
    if not len(starts):
        return None
    m = bpy.data.meshes.new(key)
    m.vertices.add(len(v)); m.vertices.foreach_set("co", v.ravel())
    m.loops.add(len(loops)); m.loops.foreach_set("vertex_index", loops)
    m.polygons.add(len(starts)); m.polygons.foreach_set("loop_start", starts)
    m.update(calc_edges=True)
    m.shade_flat()
    for mat in materials:
        m.materials.append(mat)
    if index is not None:
        m.polygons.foreach_set("material_index", index.astype("i4"))
    if tint is not None:
        m.attributes.new("tint", "FLOAT_COLOR", "FACE").data.foreach_set(
            "color", np.column_stack([tint, np.ones(len(tint))]).astype("f4").ravel())
    for name, a in floats.items():
        m.attributes.new(name, "FLOAT", "FACE").data.foreach_set("value", a.astype("f4"))
    if uv is not None:
        m.uv_layers.new(name="facade").data.foreach_set("uv", uv.astype("f4").ravel())
    return link(key, m)


# ---------- buildings: what each one is made of
pick = lambda options, size: np.array([linear(c) for c in options])[rng.integers(0, len(options), size)]
PAINT = ["#e4dccb", "#d9cfba", "#e6dcc4", "#d8c49a", "#dcc88f", "#d2ad8a", "#cfa79a", "#c2b7a3", "#b7b3aa", "#a9aba6",
         "#b9c2a8", "#a9bbc0", "#c98f6c", "#d8d5cd", "#cbbfa6"]


def looks(key):
    """Wall and roof of every building: colours, then whether it is brick, bare concrete, curtain wall or tin-roofed."""
    cls, height, area, sat = (D[f"{key}.{k}"] for k in ("cls", "height", "area", "sky"))
    n = len(cls)
    wall = pick(PAINT, n) * rng.uniform(.62, .95, (n, 1))
    is_ = lambda *names: np.isin(cls, [CLASSES.index(k) for k in names])
    roll = rng.random(n)
    brick = (roll < np.select([is_("low"), is_("mid"), is_("education")], [.22, .12, .42], .04))
    wall[brick] = pick(["#a4553a", "#96492f", "#b0654a", "#8f4b36"], brick.sum()) * rng.uniform(.75, 1.05, (brick.sum(), 1))
    bare = ~brick & (rng.random(n) < .13)
    wall[bare] = pick(["#9a968e", "#8b877f", "#a8a196"], bare.sum()) * .85
    curtain = ~brick & ~bare & (rng.random(n) < np.select([is_("commercial") & (height > 14), is_("tower")], [.55, .38], 0))
    wall[curtain] = pick(["#2f5a6b", "#27464f", "#35605a", "#3e5566", "#22333d"], curtain.sum())
    tin = (is_("low") & (height < 6.5) & (rng.random(n) < .55)) | (is_("industrial") & (height < 14) & (rng.random(n) < .7))
    roof = pick(["#a39d92", "#b0a99c", "#918b81", "#bdb5a6", "#857f77", "#a89a88"], n) * rng.uniform(.75, 1.05, (n, 1))
    roof[tin] = pick(["#8f8f8d", "#a7a8a6", "#7d5a45", "#8d5f48", "#6f8291", "#75897c", "#9b9a95", "#6b4b3c"], tin.sum())
    wide = (area > 700) & (height < 18)  # big roofs are larger than a satellite pixel, so use their real colour
    real = np.where(sat <= .04045, sat / 12.92, ((sat + .055) / 1.055) ** 2.4)
    roof[wide] = np.clip(real[wide] * 1.5, .03, .75)
    return wall, roof, brick, bare, curtain, tin


look = looks("plain" if PHOTO else "building")
n = len(D["building.cls"])
if PHOTO:  # buildings that were missing before get a look of their own
    known = D["first"] >= 0
    look = [np.where(known if a.ndim == 1 else known[:, None], a[D["first"]], b) for a, b in zip(look, looks("building"))]
wall, roof, brick, bare, curtain, tin = look

src, top = D["building.src"], D["building.roof"]
seen = D["building.seen"] > 0 if PHOTO else np.zeros(n, bool)
tin &= ~seen
mesh("building", [wall_material(), curtain_wall_material(), surface_material("roof", scale=.22, amount=.75, photo=PHOTO),
                  surface_material("tin", dirt=(.55, .36, .25), scale=.3, amount=.6, roughness=.5, metallic=.35)],
     tint=np.where(top[:, None], roof[src], wall[src]), index=np.where(top, np.where(tin[src], 3, 2), np.where(curtain[src], 1, 0)),
     uv=D["building.uv"], seed=rng.random(n)[src], brick=(brick | bare)[src], seen=seen[src])
plain = surface_material("plaster", scale=.3, amount=.6)
mesh("roofbox", [plain], tint=np.where(curtain[D["roofbox.src"], None], (.32, .31, .29), wall[D["roofbox.src"]] * .9))
ls = D["ledge.src"]
mesh("ledge", [plain], tint=np.where(curtain[ls, None], (.3, .3, .3), wall[ls] * .92))

# ---------- roads, rail, water, ground
asphalt = lambda name, c: surface_material(name, c, dirt=(1.7, 1.55, 1.35), scale=.07, amount=.45, fine=.9)
mesh("street", [asphalt("street", (.17, .155, .14))])
mesh("road", [asphalt("road", (.095, .092, .09))])
mesh("avenue", [asphalt("avenue", (.070, .069, .070))])
mesh("pavement", [surface_material("pavement", (.30, .27, .235))])
mesh("marking", [surface_material("marking", (.62, .61, .57), amount=.8)])
concrete = surface_material("concrete", (.36, .345, .32), scale=.05, amount=.6)
deck = [concrete, asphalt("deck", (.10, .098, .096))]
for key in ("flyover", "metro", "railbridge"):
    starts = D[f"{key}.starts"]
    if len(starts):
        p = D[f"{key}.v"][D[f"{key}.loops"][starts[:, None] + np.arange(4)]]
        up = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        mesh(key, deck, index=((up[:, 2] > .8 * np.linalg.norm(up, axis=1)) & (key == "flyover")))
mesh("ballast", [surface_material("ballast", (.15, .125, .105), scale=.15, fine=4.0)])
steel = Shader("steel", .35, .5)
steel.set(**{"Base Color": (.22, .17, .14), "Metallic": .8})
mesh("rails", [steel.hazy()])
mesh("park", [surface_material("park", (.105, .135, .045), dirt=(1.5, 1.1, .8), scale=.08, amount=.6, fine=.8)])
white = surface_material("white_concrete", (.60, .585, .54), scale=.12, amount=.55, roughness=.8)
pv = Shader("solar", .28, .4)
cells = pv.node("TexBrick", "Color", {"offset": 0.0}, Vector=pv.position(), Color1=(.022, .027, .038), Color2=(.028, .033, .045), Mortar=(.13, .135, .14),
                Scale=1.0, Mortar_Size=.02, Brick_Width=1.0, Row_Height=.95)
pv.set(**{"Base Color": cells})
dark = Shader("campus_glass", .08, .8)
dark.set(**{"Base Color": (.030, .042, .045)})
for key, mat in dict(lm_white=white, lm_shell=surface_material("shell", (.56, .53, .47), scale=.10, amount=.7, roughness=.85),
                     lm_concrete=surface_material("campus_concrete", (.40, .385, .355), scale=.08, amount=.5), lm_glass=dark.hazy(),
                     lm_louvre=surface_material("louvre", (.34, .30, .24), scale=.4, amount=.3, roughness=.55), lm_pv=pv.hazy(),
                     lm_turf=surface_material("turf", (.085, .17, .035), scale=.15, amount=.4), lm_track=surface_material("track", (.30, .085, .055), amount=.3),
                     lm_pool=water_material("pool", (.05, .16, .18)), lm_yellow=surface_material("stamen", (.62, .38, .05), amount=.2),
                     lm_leaf=surface_material("lily_leaf", (.06, .14, .05), amount=.3),
                     lm_platform=surface_material("platform_roof", (.31, .30, .28), scale=.2, amount=.7),
                     lm_yard=surface_material("yard", (.21, .20, .185), scale=.05, amount=.6)).items():
    if f"{key}.v" in D:
        o = mesh(key, [mat])
        if key == "lm_shell":  # thin curved shells: smooth within each one
            o.data.shade_smooth()
            o.data.set_sharp_from_angle(angle=math.radians(24))
mesh("lake", [water_material("lake", (.020, .032, .020))])
mesh("river", [water_material("river", (.030, .032, .026))])
mesh("ground", [ground_material()])


# ---------- instanced things: trees, tanks, vehicles
def scatter(name, proto, points, turn, scale):
    if not len(points):
        return
    m = bpy.data.meshes.new(name)
    m.vertices.add(len(points)); m.vertices.foreach_set("co", points.astype("f4").ravel())
    m.attributes.new("size", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", np.broadcast_to(scale, (len(points), 3)).astype("f4").ravel())
    m.attributes.new("turn", "FLOAT_VECTOR", "POINT").data.foreach_set(
        "vector", np.column_stack([np.zeros((len(points), 2)), turn]).astype("f4").ravel())
    g = bpy.data.node_groups.new(name, "GeometryNodeTree")
    for d in ("INPUT", "OUTPUT"):
        g.interface.new_socket("Geometry", in_out=d, socket_type="NodeSocketGeometry")
    add = g.nodes.new
    gi, go, inst, info = add("NodeGroupInput"), add("NodeGroupOutput"), add("GeometryNodeInstanceOnPoints"), add("GeometryNodeObjectInfo")
    info.inputs["Object"].default_value, info.inputs["As Instance"].default_value = proto, True
    g.links.new(gi.outputs[0], inst.inputs["Points"]), g.links.new(info.outputs["Geometry"], inst.inputs["Instance"])
    for attr, socket in (("size", "Scale"), ("turn", "Rotation")):
        a = add("GeometryNodeInputNamedAttribute")
        a.data_type = "FLOAT_VECTOR"
        a.inputs["Name"].default_value = attr
        g.links.new(a.outputs["Attribute"], inst.inputs[socket])
    g.links.new(inst.outputs[0], go.inputs[0])
    link(name, m).modifiers.new("scatter", "NODES").node_group = g


def prototype(name, bm, materials):
    m = bpy.data.meshes.new(name)
    bm.to_mesh(m), bm.free()
    for x in materials:
        m.materials.append(x)
    o = link(name, m)
    o.hide_render = True
    return o


def varied(name, colors, roughness, specular=.5, constant=True):
    """Each instance takes one of the colours at random."""
    s = Shader(name, roughness, specular)
    r = s.node("ValToRGB", 0, Fac=s.node("ObjectInfo", "Random")).node.color_ramp
    r.interpolation = "CONSTANT" if constant else "LINEAR"
    while len(r.elements) < len(colors):
        r.elements.new(.5)
    for i, c in enumerate(colors):
        r.elements[i].position = i / len(colors) if constant else i / (len(colors) - 1)
        r.elements[i].color = (*linear(c), 1)
    s.set(**{"Base Color": s.t.nodes["Color Ramp"].outputs[0]})
    return s


def box(bm, lo, hi, mat=0, taper=1.0):
    lo, hi = Vector(lo), Vector(hi)
    mid, size = (lo + hi) / 2, hi - lo
    made = bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Translation(mid) @ Matrix.Diagonal((*size, 1)))["verts"]
    for v in made:
        if v.co.z > mid.z:
            v.co.x = mid.x + (v.co.x - mid.x) * taper
    for f in {f for v in made for f in v.link_faces}:
        f.material_index = mat


def simple(name, color, roughness=.6, specular=.4):
    s = Shader(name, roughness, specular)
    s.set(**{"Base Color": color})
    return s.hazy()


leaf = varied("leaf", ["#22381a", "#3f5a24", "#2f4a1d", "#566b2e"], .65, .25, False)
leaf.set(**{"Base Color": leaf.mix(.35, leaf.t.nodes["Color Ramp"].outputs[0], leaf.mix(leaf.random(leaf.node("NewGeometry", "Random Per Island"), 1.0, 1.0), (.02, .045, .012), (.10, .15, .04)))})
bark = simple("bark", (.09, .065, .045), .95)
trees = []
for k in range(3):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, segments=6, radius1=.28, radius2=.12, depth=4.4, matrix=Matrix.Translation((0, 0, 2.2)))
    for f in bm.faces:
        f.material_index = 1
    lumps = np.column_stack([rng.normal(0, 1.35, (7, 2)), rng.uniform(4.2, 7.4, 7), rng.uniform(1.3, 2.2, 7)])
    for x, y, z, r in lumps:
        d = rng.normal(size=(110, 3)); d /= np.linalg.norm(d, axis=1)[:, None]
        for c in np.array([x, y, z]) + d * r * rng.uniform(.75, 1.05, (110, 1)) * [1, 1, .8]:
            a, b = rng.normal(size=(2, 3)); a /= np.linalg.norm(a); b -= a * (a @ b); b /= np.linalg.norm(b)
            w = rng.uniform(.22, .42)
            bm.faces.new([bm.verts.new(c + a * i * w + b * j * w * .7) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    trees.append(prototype(f"tree_{k}", bm, [leaf.hazy() if not k else leaf.m, bark]))
xy, r = D["tree.xy"], D["tree.rand"]
for k in range(3):
    s = (np.arange(len(xy)) % 3) == k
    z = .55 + .75 * r[s, 0]
    scatter(f"trees_{k}", trees[k], np.column_stack([xy[s], np.zeros(s.sum())]), r[s, 1] * 6.28, np.column_stack([z, z, z * (.8 + .4 * r[s, 1])]))

if PHOTO:  # trees from the drone photo and the satellite: position, crown radius, height
    c, turn = D["crown"], rng.random(len(D["crown"])) * 6.28
    for k in range(3):
        s = (np.arange(len(c)) % 3) == k
        w = c[s, 2] / 3.2
        scatter(f"real_trees_{k}", trees[k], np.column_stack([c[s, :2], np.zeros(s.sum())]), turn[s],
                np.column_stack([w, w, c[s, 3] / 8.6]))
    grey = simple("pole", (.30, .29, .27), .8)
    lampshade = simple("lampshade", (.55, .55, .53), .4)
    for lamp in (False, True):
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=.17, radius2=.10, depth=8.6, matrix=Matrix.Translation((0, 0, 4.3)))
        if lamp:
            box(bm, (0, -.05, 8.4), (1.9, .05, 8.5)), box(bm, (1.3, -.16, 8.3), (2.1, .16, 8.42), 1)
        else:
            box(bm, (-.95, -.06, 7.7), (.95, .06, 7.85)), box(bm, (-.7, -.06, 7.0), (.7, .06, 7.12))
        s = D["pole.lamp"] == lamp
        p = D["pole.xy"][s]
        scatter("lamps" if lamp else "poles", prototype("lamp" if lamp else "utility_pole", bm, [grey, lampshade]),
                np.column_stack([p, np.zeros(len(p))]), rng.random(len(p)) * 6.28, 1.0)

pr = D["plant.r"]
scatter("roof_plants", trees[1], D["plant.p"] - [0, 0, .5], pr[:, 0] * 6.28, np.repeat(.16 + .20 * pr[:, 1:], 3, 1))

if "facade.p" in D:
    fr = D["facade.r"]
    scatter("facade_plants", trees[2], D["facade.p"] - [0, 0, .7], fr[:, 0] * 6.28, np.column_stack([.17 + .1 * fr[:, 1]] * 2 + [.24 + .22 * fr[:, 0]]))
    bm = bmesh.new()
    box(bm, (-6.1, -1.22, 0), (6.1, 1.22, 2.55))
    for x in np.arange(-5.8, 5.9, .58):  # ribs of the corrugated sides
        box(bm, (x - .13, -1.25, .15), (x + .13, 1.25, 2.42))
    crate = prototype("container", bm, [varied("container_paint", ["#8c3b2a", "#2f5b86", "#3f6b4d", "#a8662f", "#8a8d8c", "#5d2f2c", "#c2bfb6", "#31536b"], .55).hazy()])
    scatter("container_all", crate, D["container.p"], D["container.turn"], 1.0)

bm = bmesh.new()
bmesh.ops.create_cone(bm, cap_ends=True, segments=14, radius1=.62, radius2=.58, depth=1.35, matrix=Matrix.Translation((0, 0, 1.0)))
bmesh.ops.create_cone(bm, cap_ends=True, segments=14, radius1=.58, radius2=.18, depth=.25, matrix=Matrix.Translation((0, 0, 1.8)))
box(bm, (-.6, -.6, 0), (.6, .6, .33), 1)
tank = prototype("tank", bm, [varied("tank", ["#16171a", "#1a1b1e", "#141518", "#2d5f9a", "#c9c7c0"], .4).hazy(), concrete])
scatter("tanks", tank, D["tank.p"], D["tank.r"][:, 0] * 6.28, np.repeat(.85 + .5 * D["tank.r"][:, 1:], 3, 1))

glass = simple("vehicle_glass", (.012, .015, .018), .08, .8)
tyre = simple("tyre", (.012, .012, .012), .9)
bm = bmesh.new()
box(bm, (-2.1, -.84, .28), (2.1, .84, .88)), box(bm, (-1.35, -.76, .88), (1.05, .76, 1.42), 1, .74)
box(bm, (-.98, -.72, 1.42), (.68, .72, 1.47)), box(bm, (-1.7, -.86, 0), (-1.0, .86, .55), 2), box(bm, (1.0, -.86, 0), (1.7, .86, .55), 2)
car = prototype("car", bm, [varied("car_paint", ["#e8e8e6", "#b9bcbf", "#f0efea", "#1a1b1d", "#6d7175", "#7c1d1c", "#e4e3df", "#1f3350"], .25).hazy(), glass, tyre])
bm = bmesh.new()
box(bm, (-5, -1.25, .45), (5, 1.25, 1.55)), box(bm, (-4.9, -1.22, 1.55), (4.95, 1.22, 2.4), 1), box(bm, (-5, -1.25, 2.4), (5, 1.25, 3.0))
box(bm, (-3.6, -1.27, 0), (-2.6, 1.27, .8), 2), box(bm, (2.6, -1.27, 0), (3.6, 1.27, .8), 2)
bus = prototype("bus", bm, [varied("bus_paint", ["#a3282a", "#d8d5cc", "#2c5f8f", "#2f7a4d", "#c9a13a", "#b8b6b0"], .45).hazy(), glass, tyre])
bm = bmesh.new()
box(bm, (-1.3, -.64, .3), (.95, .64, .95)), box(bm, (-1.25, -.62, .95), (.75, .62, 1.55), 1), box(bm, (-1.35, -.68, 1.55), (.9, .68, 1.72))
cng = prototype("cng", bm, [simple("cng_green", tuple(linear("#1f6b3a")), .5), glass])
bm = bmesh.new()
box(bm, (-1.2, -.5, .35), (.1, .5, .85)), box(bm, (-1.25, -.55, 1.35), (.0, .55, 1.75)), box(bm, (.1, -.06, .5), (1.2, .06, .75), 1)
box(bm, (.35, -.22, .8), (.7, .22, 1.6), 1), box(bm, (-1.0, -.62, 0), (-.2, .62, .5), 1)
rick = prototype("rickshaw", bm, [varied("rickshaw_hood", ["#2f5fa0", "#a32c33", "#2f7f55", "#c98a2b", "#7a2f6a"], .6).hazy(), tyre])
bm = bmesh.new()
box(bm, (-9.9, -1.5, .7), (9.9, 1.5, 1.9)), box(bm, (-9.6, -1.48, 1.9), (9.6, 1.48, 2.7), 1), box(bm, (-9.9, -1.5, 2.7), (9.9, 1.5, 3.3), 2)
box(bm, (-9.8, -1.25, 3.3), (9.8, 1.25, 3.7), 3), box(bm, (-8, -1.2, 0), (-5.5, 1.2, .7), 4), box(bm, (5.5, -1.2, 0), (8, 1.2, .7), 4)
coach = prototype("coach", bm, [simple("coach_green", tuple(linear("#1d5a3c"))), glass, simple("coach_band", tuple(linear("#8f2f2a"))),
                                simple("coach_roof", (.30, .29, .27), .7), tyre])
for name, proto in (("coach", coach), ("car", car), ("bus", bus), ("cng", cng), ("rickshaw", rick)):
    scatter(f"{name}_all", proto, D[f"{name}.p"], D[f"{name}.turn"], 1.0)

# ---------- daylight, camera, render settings
heading = lambda az, el: Vector((math.sin(math.radians(az)) * math.cos(math.radians(el)),
                                 math.cos(math.radians(az)) * math.cos(math.radians(el)), math.sin(math.radians(el))))
sun = bpy.data.lights.new("sun", "SUN")
sun.energy, sun.angle, sun.color = 7.0, math.radians(.7), (1, .92, .79)
link("sun", sun).rotation_euler = heading(JOB["sun_azimuth"], JOB["sun_elevation"]).to_track_quat("Z", "Y").to_euler()
world = scene.world = bpy.data.worlds.new("sky")
world.use_nodes = True
w = world.node_tree
sky = w.nodes.new("ShaderNodeTexSky")
sky.sky_type, sky.sun_disc = "MULTIPLE_SCATTERING", False
sky.sun_elevation, sky.sun_rotation = math.radians(JOB["sun_elevation"]), math.radians(JOB["sun_azimuth"])
sky.aerosol_density = 2.0
bg = next(x for x in w.nodes if x.type == "BACKGROUND")
w.links.new(sky.outputs[0], bg.inputs[0])
bg.inputs[1].default_value = JOB.get("sky", .09)

for i, (name, v) in enumerate(VIEWS.items(), 1):
    view = heading(v["look"], -v["pitch"])
    cam = bpy.data.cameras.new(name)
    cam.lens, cam.clip_start, cam.clip_end = v["lens"], 5, 60000
    co = link(name, cam)
    co.location = Vector((*v["center"], v.get("height", 8))) - view * v["distance"]
    co.rotation_euler = view.to_track_quat("-Z", "Y").to_euler()
    scene.timeline_markers.new(name, frame=i).camera = co
    scene["haze"] = float(v["haze"])
    scene.keyframe_insert('["haze"]', frame=i)
scene.frame_start, scene.frame_end = 1, len(VIEWS)
scene.frame_set(1)
scene.camera = bpy.data.objects[next(iter(VIEWS))]
r = scene.render
r.engine, (r.resolution_x, r.resolution_y), r.resolution_percentage = "CYCLES", JOB["res"], 100
c = scene.cycles
c.use_adaptive_sampling, c.adaptive_threshold, c.seed = True, .02, 1
c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transmission_bounces = 5, 3, 2, 1
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - High Contrast"
scene.view_settings.exposure = JOB["exposure"]
result.update(views=list(VIEWS), buildings=n, trees=len(xy), vehicles=sum(len(D[f"{k}.p"]) for k in ("car", "bus", "cng", "rickshaw")))
