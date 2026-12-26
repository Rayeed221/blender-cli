"""Build a render-ready Blender scene from data/<crop>.npz.

Run through blender-cli:  DHAKA_JOB='{"crop":"hatirjheel", ...}' blender-cli run scene.py --save out/x.blend
Job keys: root, crop, palette, height_scale, center [lon-free local x,y], width_m, azimuth, elevation, res [w,h], sun_azimuth, sun_elevation
"""
import json, math, os
import bpy, mathutils
import numpy as np

JOB = {"palette": "terracotta", "height_scale": 1.5, "azimuth": -20, "elevation": 42, "width_m": 3000, "center": None,
       "res": [1920, 1080], "sun_azimuth": 262, "sun_elevation": 33, **json.loads(os.environ["DHAKA_JOB"])}
ROOT = JOB["root"]
D = np.load(f"{ROOT}/data/{JOB['crop']}.npz")
PAL = json.load(open(f"{ROOT}/palettes.json"))[JOB["palette"]]
CLASSES = ["low", "mid", "tower", "commercial", "civic", "education", "religious", "industrial", "transit"]


def linear(h):
    c = np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)]) / 255
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
scene = bpy.context.scene


def link(name, data):
    o = bpy.data.objects.new(name, data)
    scene.collection.objects.link(o)
    return o


def material(name, color=None, roughness=.85, attribute=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n, b = m.node_tree.nodes, m.node_tree.nodes["Principled BSDF"]
    b.inputs["Roughness"].default_value = roughness
    b.inputs["Specular IOR Level"].default_value = .25
    if color is not None:
        b.inputs["Base Color"].default_value = (*linear(color), 1)
    if attribute:
        a = n.new("ShaderNodeAttribute")
        a.attribute_name = attribute
        m.node_tree.links.new(a.outputs["Color"], b.inputs["Base Color"])
    return m


def mesh(key, mat, color=None):
    v, loops, starts = (D[f"{key}.{k}"] for k in ("v", "loops", "starts"))
    if not len(starts):
        return None
    m = bpy.data.meshes.new(key)
    m.vertices.add(len(v)); m.vertices.foreach_set("co", v.ravel())
    m.loops.add(len(loops)); m.loops.foreach_set("vertex_index", loops)
    m.polygons.add(len(starts)); m.polygons.foreach_set("loop_start", starts)
    m.update(calc_edges=True)
    m.shade_flat()
    if color is not None:
        a = m.attributes.new("tint", "FLOAT_COLOR", "FACE")
        a.data.foreach_set("color", np.column_stack([color, np.ones(len(color))]).astype("f4").ravel())
    m.materials.append(mat)
    return link(key, m)


# ---------- building colour: neighbourhood first, then height, then a small personal shift
def building_colors():
    cls, block, h, xy, r = (D[f"building.{k}"] for k in ("cls", "block", "height", "xy", "rand"))
    base = np.array([linear(c) for c in PAL["blocks"]])
    patch = np.floor(xy / 700).astype(int)  # areas outside any road block
    family = np.where(block >= 0, block * 7919 + 13, np.abs(patch[:, 0] * 73856093 ^ patch[:, 1] * 19349663)) % len(base)
    stray = r[:, 0] < .30
    family = np.where(stray, (r[:, 0] / .30 * len(base)).astype(int), family)
    c = base[family]
    for k in CLASSES[2:]:
        opts = np.array([linear(x) for x in PAL[k]])
        sel = cls == CLASSES.index(k)
        c[sel] = opts[(r[sel, 1] * len(opts)).astype(int)]
    lift = np.clip((h - 6) / 40, 0, 1)[:, None]
    c = c * (1 - .12 * lift) + .12 * lift
    return np.clip(c * (.84 + .30 * r[:, 1:2]), 0, 1)


tint = building_colors()
facade = material("facade", attribute="tint", roughness=.75)
nt = facade.node_tree
geo, sep = nt.nodes.new("ShaderNodeTexCoord"), nt.nodes.new("ShaderNodeSeparateXYZ")
nrm, nsep = nt.nodes.new("ShaderNodeNewGeometry"), nt.nodes.new("ShaderNodeSeparateXYZ")


def math_node(op, a, b):
    m = nt.nodes.new("ShaderNodeMath")
    m.operation = op
    for i, x in enumerate((a, b)):
        if isinstance(x, (int, float)):
            m.inputs[i].default_value = x
        else:
            nt.links.new(x, m.inputs[i])
    return m.outputs[0]


# floor bands: a darker window strip on each 3.2 m storey, walls only
nt.links.new(geo.outputs["Object"], sep.inputs[0]); nt.links.new(nrm.outputs["Normal"], nsep.inputs[0])
storey = math_node("MODULO", math_node("DIVIDE", sep.outputs["Z"], 3.2), 1.0)
band = math_node("MULTIPLY", math_node("GREATER_THAN", storey, .38), math_node("LESS_THAN", storey, .80))
wall = math_node("LESS_THAN", nsep.outputs["Z"], .5)
dark = math_node("SUBTRACT", 1.0, math_node("MULTIPLY", math_node("MULTIPLY", band, wall), .38))
bsdf = nt.nodes["Principled BSDF"]
src = bsdf.inputs["Base Color"].links[0].from_socket
mul = nt.nodes.new("ShaderNodeVectorMath"); mul.operation = "SCALE"
nt.links.new(src, mul.inputs[0]); nt.links.new(dark, mul.inputs["Scale"]); nt.links.new(mul.outputs[0], bsdf.inputs["Base Color"])

roof = D["building.roof"]
face = tint[D["building.src"]]
face = np.where(roof[:, None], face * .9 + .07, face)
scaled = [mesh("building", facade, face), mesh("roofbox", material("roofbox", attribute="tint"), tint[D["roofbox.src"]] * .8 + .1)]
for key in ("flyover", "metro", "railbridge"):
    scaled.append(mesh(key, material(key, PAL["flyover" if key == "railbridge" else key], .7)))
for o in filter(None, scaled):
    o.scale.z = JOB["height_scale"]
for key in ("street", "road", "avenue"):
    mesh(key, material(key, PAL[key], .9))
mesh("park", material("park", PAL["park"], .95))

# ---------- water
for key in ("lake", "river"):
    m = material(key, PAL[key], .12)
    t = m.node_tree
    noise, bump = t.nodes.new("ShaderNodeTexNoise"), t.nodes.new("ShaderNodeBump")
    co = t.nodes.new("ShaderNodeTexCoord")
    noise.inputs["Scale"].default_value = .06
    noise.inputs["Detail"].default_value = 4
    bump.inputs["Strength"].default_value = .12
    t.links.new(co.outputs["Object"], noise.inputs["Vector"]); t.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    t.links.new(bump.outputs["Normal"], t.nodes["Principled BSDF"].inputs["Normal"])
    mesh(key, m)

# ---------- ground, tinted by satellite greenness
ndvi, (gx0, gy0, gx1, gy1) = D["ndvi"], D["ndvi_bounds"]
img = bpy.data.images.new("greenness", ndvi.shape[1], ndvi.shape[0], float_buffer=True, is_data=True)
g = np.clip((ndvi[::-1] - .18) / .40, 0, 1)
img.pixels.foreach_set(np.dstack([g, g, g, np.ones_like(g)]).astype("f4").ravel())
img.pack()
gm = material("ground", roughness=.95)
t = gm.node_tree
co, mp, tex, mix = (t.nodes.new(f"ShaderNode{k}") for k in ("TexCoord", "Mapping", "TexImage", "Mix"))
mp.inputs["Location"].default_value = (-gx0 / (gx1 - gx0), -gy0 / (gy1 - gy0), 0)
mp.inputs["Scale"].default_value = (1 / (gx1 - gx0), 1 / (gy1 - gy0), 1)
tex.image, tex.extension, tex.interpolation = img, "EXTEND", "Cubic"
mix.data_type = "RGBA"
fac = next(s for s in mix.inputs if s.name == "Factor" and s.type == "VALUE")
a, b = (next(s for s in mix.inputs if s.name == k and s.type == "RGBA") for k in "AB")
a.default_value, b.default_value = ((*linear(c), 1) for c in PAL["ground"])
t.links.new(co.outputs["Object"], mp.inputs["Vector"]); t.links.new(mp.outputs[0], tex.inputs["Vector"])
t.links.new(tex.outputs["Color"], fac)
t.links.new(next(s for s in mix.outputs if s.type == "RGBA"), t.nodes["Principled BSDF"].inputs["Base Color"])
mesh("ground", gm)

# ---------- trees
import bmesh
bm = bmesh.new()
for x, y, z, r in ((0, 0, 4.2, 2.9), (1.7, .9, 3.4, 2.1), (-1.5, 1.0, 3.6, 2.0), (.2, -1.7, 3.3, 2.0)):
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=r, matrix=mathutils.Matrix.Translation((x, y, z)))
crown = bpy.data.meshes.new("crown"); bm.to_mesh(crown); bm.free()
tm = material("tree", roughness=.9)
t = tm.node_tree
info, ramp = t.nodes.new("ShaderNodeObjectInfo"), t.nodes.new("ShaderNodeValToRGB")
for e, c in zip(ramp.color_ramp.elements, PAL["trees"]):
    e.color = (*linear(c), 1)
t.links.new(info.outputs["Random"], ramp.inputs[0]); t.links.new(ramp.outputs[0], t.nodes["Principled BSDF"].inputs["Base Color"])
crown.materials.append(tm)
proto = link("tree_proto", crown); proto.hide_render = True
xy, r = D["tree.xy"], D["tree.rand"]
if len(xy):
    pm = bpy.data.meshes.new("trees"); pm.vertices.add(len(xy))
    pm.vertices.foreach_set("co", np.column_stack([xy, np.zeros(len(xy))]).astype("f4").ravel())
    s = .65 + .75 * r[:, 0]
    pm.attributes.new("size", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", np.column_stack([s, s, s * (.85 + .4 * r[:, 1])]).astype("f4").ravel())
    pm.attributes.new("turn", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", np.column_stack([0 * s, 0 * s, r[:, 1] * 6.28]).astype("f4").ravel())
    gn = bpy.data.node_groups.new("scatter", "GeometryNodeTree")
    for d in ("INPUT", "OUTPUT"):
        gn.interface.new_socket("Geometry", in_out=d, socket_type="NodeSocketGeometry")
    N = gn.nodes.new
    gi, go, inst, oi = N("NodeGroupInput"), N("NodeGroupOutput"), N("GeometryNodeInstanceOnPoints"), N("GeometryNodeObjectInfo")
    oi.inputs["Object"].default_value = proto
    oi.inputs["As Instance"].default_value = True
    gn.links.new(gi.outputs[0], inst.inputs["Points"]); gn.links.new(oi.outputs["Geometry"], inst.inputs["Instance"])
    for name, socket in (("size", "Scale"), ("turn", "Rotation")):
        a = N("GeometryNodeInputNamedAttribute"); a.data_type = "FLOAT_VECTOR"; a.inputs["Name"].default_value = name
        gn.links.new(a.outputs["Attribute"], inst.inputs[socket])
    gn.links.new(inst.outputs[0], go.inputs[0])
    link("trees", pm).modifiers.new("scatter", "NODES").node_group = gn

# ---------- light, camera, render settings
direction = lambda az, el: mathutils.Vector((math.sin(math.radians(az)) * math.cos(math.radians(el)),
                                             math.cos(math.radians(az)) * math.cos(math.radians(el)), math.sin(math.radians(el))))
sun = bpy.data.lights.new("sun", "SUN")
sun.energy, sun.angle, sun.color = 6.5, math.radians(1.0), (1, .88, .72)
so = link("sun", sun); so.rotation_euler = direction(JOB["sun_azimuth"], JOB["sun_elevation"]).to_track_quat("Z", "Y").to_euler()
world = bpy.data.worlds.new("sky"); scene.world = world
world.use_nodes = True
bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
bg.inputs[0].default_value, bg.inputs[1].default_value = (.50, .68, 1, 1), .52

x0, y0, x1, y1 = D["box"]
cx, cy = JOB["center"] or ((x0 + x1) / 2, (y0 + y1) / 2)
back = direction(180 + JOB["azimuth"], JOB["elevation"])
cam = bpy.data.cameras.new("camera"); cam.type = "ORTHO"
w, h = JOB["res"]
cam.ortho_scale = JOB["width_m"] * max(1, h / w)
cam.clip_start, cam.clip_end = 10, 120000
co = link("camera", cam); co.location = mathutils.Vector((cx, cy, 0)) + back * 40000
co.rotation_euler = back.to_track_quat("Z", "Y").to_euler()
scene.camera = co
rd = scene.render
rd.engine, rd.resolution_x, rd.resolution_y, rd.resolution_percentage = "CYCLES", w, h, 100
scene.cycles.use_adaptive_sampling, scene.cycles.adaptive_threshold, scene.cycles.seed = True, .02, 1
scene.cycles.max_bounces, scene.cycles.diffuse_bounces = 6, 3
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Punchy"
scene.view_settings.exposure = JOB.get("exposure", .50)
result.update(objects=len(scene.objects), buildings=len(D["building.cls"]), trees=len(xy), palette=JOB["palette"],
              height_scale=JOB["height_scale"])
