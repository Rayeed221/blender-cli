"""Short film of a drone flying through the refined city, every frame saved as its own picture.

  blender -b out/dhaka_refined.blend -P film.py -- crop     only the part of the city around the flight -> out/film/city.blend
  blender -b out/film/city.blend -P film.py -- render       frames that are missing -> out/film/frames/0001.png ...
  blender -b out/film/city.blend -P film.py -- again        renders some of them a second time -> out/film/again
  python film.py check                                      compares both and looks for jumps -> out/film/check.json
  python film.py video                                      out/film/drone.mp4
The place of the drone and the camera depends on the frame number only, so a stopped job goes on exactly where it was.
The camera keeps one angle and one distance to the drone in every frame: config.json, "film".
"""
import json, math, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
F = json.load(open(HERE / "config.json"))["film"]
OUT = HERE / "out/film"
AGAIN = [1, *range(F["again_every"], F["frames"] + 1, F["again_every"])]


def drone_at(frame):
    """Middle of the drone in frame 1, 2, ...: a straight line at one height and speed."""
    a, d = math.radians(F["direction"]), (frame - 1) / F["fps"] * F["speed"]
    return F["start"][0] + math.cos(a) * d, F["start"][1] + math.sin(a) * d, F["start"][2]


def crop():
    """Cut everything further than F["reach"] from the middle of the flight, which makes a frame much faster."""
    import bpy
    a, b = drone_at(1), drone_at(F["frames"])
    g = bpy.data.node_groups.new("crop", "GeometryNodeTree")
    for d in ("INPUT", "OUTPUT"):
        g.interface.new_socket("Geometry", in_out=d, socket_type="NodeSocketGeometry")
    n = {k: g.nodes.new(k) for k in ("NodeGroupInput", "NodeGroupOutput", "GeometryNodeInputPosition", "ShaderNodeVectorMath", "FunctionNodeCompare", "GeometryNodeDeleteGeometry")}
    flat, far, cut = n["ShaderNodeVectorMath"], n["FunctionNodeCompare"], n["GeometryNodeDeleteGeometry"]
    flat.operation, flat.inputs[1].default_value = "DISTANCE", ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 0)
    far.operation, far.inputs[1].default_value, cut.domain = "GREATER_THAN", F["reach"], "POINT"
    for x, y in ((n["GeometryNodeInputPosition"].outputs[0], flat.inputs[0]), (flat.outputs["Value"], far.inputs[0]), (far.outputs[0], cut.inputs["Selection"]),
                 (n["NodeGroupInput"].outputs[0], cut.inputs[0]), (cut.outputs[0], n["NodeGroupOutput"].inputs[0])):
        g.links.new(x, y)
    for o in [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.hide_render]:
        before = len(o.data.vertices)
        if before < 1000 or o.name in ("earth", "plain"):  # single large surfaces
            continue
        if not any(math.dist(v.co[:2], flat.inputs[1].default_value[:2]) < F["reach"] for v in o.data.vertices):
            bpy.data.objects.remove(o)
            continue
        m = o.modifiers.new("crop", "NODES")
        m.node_group = g
        with bpy.context.temp_override(object=o, active_object=o):
            bpy.ops.object.modifier_move_to_index(modifier="crop", index=0)
            bpy.ops.object.modifier_apply(modifier="crop")
        print(o.name, before, "->", len(o.data.vertices), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "city.blend"), copy=True)


def render(job):
    import bpy, bmesh
    from mathutils import Matrix, Vector
    scene = bpy.context.scene
    scene.timeline_markers.clear()  # the views of scene.py switch cameras by frame
    scene.animation_data_clear()
    scene["haze"] = float(F["haze"])

    def paint(name, colour, rough=.4, metal=0., glow=0.):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        b.inputs["Base Color"].default_value, b.inputs["Roughness"].default_value, b.inputs["Metallic"].default_value = (*colour, 1), rough, metal
        b.inputs["Emission Color"].default_value, b.inputs["Emission Strength"].default_value = (*colour, 1), glow
        return m

    drone = bpy.data.objects.new("drone", None)
    scene.collection.objects.link(drone)

    def part(name, mat, make, place=Matrix(), parent=drone, soft=0.):
        mesh, b = bpy.data.meshes.new(name), bmesh.new()
        make(b)
        b.to_mesh(mesh)
        b.free()
        mesh.materials.append(mat)
        for p in mesh.polygons:
            p.use_smooth = bool(soft)
        o = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(o)
        o.parent, o.matrix_local = parent, place
        if soft:
            v = o.modifiers.new("soft", "BEVEL")
            v.width, v.segments, v.limit_method = soft, 4, "ANGLE"
        return o

    box = lambda x, y, z: lambda b: bmesh.ops.create_cube(b, size=1, matrix=Matrix.Diagonal((x, y, z, 1)))
    rod = lambda r, h, r2=None: lambda b: bmesh.ops.create_cone(b, cap_ends=True, segments=32, radius1=r, radius2=r if r2 is None else r2, depth=h)
    at = Matrix.Translation
    shell, dark, metal = paint("drone_shell", (.78, .79, .80), .3), paint("drone_dark", (.02, .021, .024), .45), paint("drone_metal", (.35, .36, .38), .3, 1)
    red, green = paint("drone_red", (1, .03, .02), .4, 0, 6), paint("drone_green", (.02, 1, .12), .4, 0, 6)
    blur = paint("drone_blur", (.03, .03, .035), .5)
    next(n for n in blur.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Alpha"].default_value = .16
    part("body", shell, box(.30, .15, .085), soft=.03)  # x is forward
    part("battery", dark, box(.17, .09, .05), at((-.03, 0, .055)), soft=.012)
    part("gimbal", dark, box(.05, .06, .05), at((.15, 0, -.06)), soft=.015)
    part("lens", metal, rod(.018, .03), at((.185, 0, -.06)) @ Matrix.Rotation(math.pi / 2, 4, "Y"))
    props = []
    for i, (sx, sy) in enumerate(((1, 1), (1, -1), (-1, -1), (-1, 1))):
        tip = Vector((.25 * sx, .28 * sy, .03))
        root = Vector((.10 * sx, .05 * sy, 0))
        way = tip - root
        part("arm", shell, box(way.length, .030, .024), at((tip + root) / 2) @ way.to_track_quat("X", "Z").to_matrix().to_4x4(), soft=.008)
        part("motor", dark, rod(.024, .05), at(tip + Vector((0, 0, .015))))
        part("light", red if sy > 0 else green, rod(.009, .012), at(tip - Vector((0, 0, .018))))
        part("leg", dark, rod(.006, .13), at(tip * .72 - Vector((0, 0, .075))))
        part("turning", blur, rod(.165, .002), at(tip + Vector((0, 0, .049))))
        props.append((part("blade", dark, box(.32, .020, .004), at(tip + Vector((0, 0, .045))), soft=.0015), tip + Vector((0, 0, .045)), 1 if i % 2 else -1))

    cam = bpy.data.cameras.new("film")
    cam.lens, cam.clip_start, cam.clip_end = F["lens"], .1, 60000
    eye = bpy.data.objects.new("film", cam)
    scene.collection.objects.link(eye)
    scene.camera = eye
    turn = Matrix.Rotation(math.radians(F["direction"]), 4, "Z")
    # seen from behind and above: fixed to the flight direction, never to the tilt of the drone
    behind, above = F["camera"]
    look = turn @ Vector((math.cos(math.radians(F["pitch"])), 0, -math.sin(math.radians(F["pitch"]))))
    view = look.to_track_quat("-Z", "Y").to_matrix().to_4x4()

    r, c = scene.render, scene.cycles
    (r.resolution_x, r.resolution_y), r.resolution_percentage, r.use_persistent_data = F["res"], 100, True
    r.image_settings.file_format, r.image_settings.color_mode, r.image_settings.compression = "PNG", "RGB", 30
    c.samples, c.use_denoising, c.denoiser, c.seed, c.use_animated_seed = F["samples"], True, "OPENIMAGEDENOISE", 1, False
    c.adaptive_threshold, c.adaptive_min_samples, c.max_bounces, c.transparent_max_bounces = .05, 0, 3, 8
    folder = OUT / ("again" if job == "again" else "frames")
    folder.mkdir(parents=True, exist_ok=True), (OUT / "again").mkdir(exist_ok=True)
    log = open(OUT / f"{folder.name}.jsonl", "a")

    def shoot(frame, to):
        if to.exists():
            return
        begin, p = time.time(), Vector(drone_at(frame))
        drone.matrix_world = at(p) @ turn @ Matrix.Rotation(math.radians(F["lean"]), 4, "Y")
        eye.matrix_world = at(p + turn @ Vector((-behind, 0, above))) @ view
        for o, tip, way in props:
            o.matrix_local = at(tip) @ Matrix.Rotation(math.radians(way * 47 * frame), 4, "Z")
        r.filepath = str(OUT / f"writing_{folder.name}.png")
        bpy.ops.render.render(write_still=True)
        Path(r.filepath).rename(to)  # a picture is there only when it is complete
        now = bpy.context.evaluated_depsgraph_get()
        log.write(json.dumps({"file": to.name, "frame": frame, "time": time.time(), "camera": [list(x) for x in eye.evaluated_get(now).matrix_world],
                              "drone": [list(x) for x in drone.evaluated_get(now).matrix_world]}) + "\n")
        log.flush()
        print("saved", to.name, round(time.time() - begin), "s", flush=True)

    for frame in (AGAIN if job == "again" else range(1, F["frames"] + 1)):
        shoot(frame, folder / f"{frame:04d}.png")
        if job == "render" and frame % (2 * F["again_every"]) == 0:  # the first frame once more, to notice any drift early
            shoot(1, OUT / "again" / f"0001_after_{frame:04d}.png")


def shift(a, b):
    """How far picture b lies from picture a, in pixels right and down, to about a hundredth of a pixel."""
    import numpy as np
    from scipy import ndimage
    grey = lambda p: ndimage.gaussian_filter(p.astype(float) if p.ndim == 2 else p.astype(float).mean(2), 1)
    a, b = grey(a), grey(b)
    total = np.zeros(2)
    gy, gx = (g[8:-8, 8:-8].ravel() for g in np.gradient(a))
    for _ in range(12):
        moved = ndimage.shift(b, -total[::-1], order=3, mode="nearest") if total.any() else b
        d = (a - moved)[8:-8, 8:-8].ravel()
        step = np.linalg.lstsq(np.array([[gx @ gx, gx @ gy], [gx @ gy, gy @ gy]]), np.array([gx @ d, gy @ d]), rcond=None)[0]
        total += step
        if np.abs(step).max() < 1e-4:
            break
    return total


def check():
    import numpy as np
    from PIL import Image
    log = {}
    for name in ("frames", "again"):
        for line in (OUT / f"{name}.jsonl").read_text().splitlines() if (OUT / f"{name}.jsonl").exists() else ():
            row = json.loads(line)
            log[row["file"] if "after" in row["file"] else f"{name}/{row['file']}"] = row
    read = lambda p: np.asarray(Image.open(p).convert("RGB")).astype(int)
    first, frames = log["frames/0001.png"], [log[f"frames/{i:04d}.png"] for i in range(1, F["frames"] + 1)]
    cam, body = (np.array([f[k] for f in frames]) for k in ("camera", "drone"))
    angle = np.degrees(2 * np.arcsin(np.minimum(np.linalg.norm(cam[:, :3, :3] - cam[0, :3, :3], axis=(1, 2)) / 8 ** .5, 1)))
    offset = np.linalg.norm((cam[:, :3, 3] - body[:, :3, 3]) - (cam[0, :3, 3] - body[0, :3, 3]), axis=1)
    plan = np.linalg.norm(body[:, :3, 3] - [drone_at(i) for i in range(1, F["frames"] + 1)], axis=1)
    repeats = []
    for p in sorted((OUT / "again").glob("*.png")):
        row = log[p.name if "after" in p.name else f"again/{p.name}"]
        a, b = read(OUT / f"frames/{row['frame']:04d}.png"), read(p)
        move = shift(a, b)
        repeats.append({"file": p.name, "minutes_later": round((row["time"] - log[f"frames/{row['frame']:04d}.png"]["time"]) / 60, 1), "pixels_changed": int((a != b).any(2).sum()),
                        "largest_change_of_255": int(np.abs(a - b).max()), "shift_px": [round(float(x), 4) for x in move]})
    change, last = [], None
    for i in range(1, F["frames"] + 1):
        p = read(OUT / f"frames/{i:04d}.png")
        assert p.shape == (F["res"][1], F["res"][0], 3), i
        change += [] if last is None else [float(np.abs(p - last).mean())]
        last = p
    result = {"frames": F["frames"], "camera_angle_change_deg": float(angle.max()), "camera_to_drone_change_m": float(offset.max()), "drone_off_plan_m": float(plan.max()),
              "change_between_frames": {"least": round(min(change), 2), "middle": round(float(np.median(change)), 2), "most": round(max(change), 2), "most_at": change.index(max(change)) + 2},
              "repeats": repeats}
    (OUT / "check.json").write_text(json.dumps(result, indent=1))
    print(json.dumps(result, indent=1))


def video():
    missing = [i for i in range(1, F["frames"] + 1) if not (OUT / f"frames/{i:04d}.png").exists()]
    assert not missing, f"{len(missing)} frames missing, first {missing[:1]}"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", str(F["fps"]), "-i", str(OUT / "frames/%04d.png"), "-c:v", "libx264", "-crf", "17", "-preset", "slow",
                    "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                    "-movflags", "+faststart", str(OUT / "drone.mp4")], check=True)


if __name__ == "__main__":
    job = sys.argv[-1]
    if job == "crop":
        crop()
    if job in ("render", "again"):
        render(job)
    if job in ("check", "video"):
        {"check": check, "video": video}[job]()
