"""Blender (5.2) script: control passes for a rig, a clip and cameras. Run by control_render.py on ai2:

    blender -b --python-exit-code 1 --python render_control.py -- --rig R --table T --clip C --out O [options]

Writes O/<direction>/{skeleton,depth,normal,mannequin}/f_0000.png ..., O/<direction>/keypoints.json,
O/<direction>/still/, and O/report.json. Prints CONTROL_RENDER_DONE as its last line.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cameras  # noqa: E402
import keypoints  # noqa: E402
import passes  # noqa: E402
import pngio  # noqa: E402
import timing  # noqa: E402

KEYS = {"magenta": (255, 0, 255), "green": (0, 190, 60)}
PASSES = ("skeleton", "depth", "normal", "mannequin")


class Refusal(Exception):
    pass


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--rig", required=True); ap.add_argument("--table", required=True)
    ap.add_argument("--clip", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--directions", default="down")
    ap.add_argument("--size", default="832x480"); ap.add_argument("--fps", type=float, default=16)
    ap.add_argument("--frames", type=int, default=81); ap.add_argument("--still-frame", type=float)
    ap.add_argument("--one-shot", action="store_true"); ap.add_argument("--fill", type=float, default=0.8)
    ap.add_argument("--key", default="magenta", choices=sorted(KEYS))
    ap.add_argument("--projection", default="ortho", choices=["ortho", "persp"])
    ap.add_argument("--elevation", type=float, default=cameras.DIMETRIC_ELEVATION)
    ap.add_argument("--focal", type=float, default=50.0)
    ap.add_argument("--engine", default="cycles", choices=["cycles", "eevee"],
                    help="cycles renders on the CPU only; eevee needs the GPU (and its reeve claim)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--debug-raise", action="store_true", help="test only: raise after the first frame")
    ap.add_argument("--debug-pose", help="test only: BONE:DEG, an extra turn about `up` at the still frame")
    ap.add_argument("--debug-save-blend", action="store_true", help="test only: also save the loaded rig as OUT/rig.blend")
    return ap.parse_args(argv)


# --- scene ---------------------------------------------------------------------------------------------------------

def load_rig(path, armature_name):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    path = Path(path)
    if path.suffix.lower() in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif path.suffix.lower() == ".blend":
        with bpy.data.libraries.load(str(path)) as (src, dst):
            dst.objects = list(src.objects); dst.actions = list(src.actions)
        for o in dst.objects:
            if o is not None:
                bpy.context.scene.collection.objects.link(o)
    else:
        raise Refusal(f"{path}: rig must be .glb, .gltf or .blend")
    arms = {o.name: o for o in bpy.context.scene.objects if o.type == "ARMATURE"}
    arm = arms[keypoints.pick_armature(arms, armature_name)]

    def under(o):
        p = o.parent
        while p is not None:
            if p == arm:
                return True
            p = p.parent
        return any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)

    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and under(o) and not o.hide_render]
    helpers = [o.name for o in bpy.context.scene.objects if o.type == "MESH" and o not in meshes]
    for o in bpy.context.scene.objects:                # only the rig's meshes render
        if o.type == "MESH" and o not in meshes:
            o.hide_render = True
    return arm, meshes, helpers


def set_clip(arm, name):
    actions = sorted(a.name for a in bpy.data.actions)
    if name not in actions:
        raise Refusal(f"clip {name!r} not in the rig; its actions are: {', '.join(actions)}")
    act = bpy.data.actions[name]
    ad = arm.animation_data or arm.animation_data_create()
    for tr in list(ad.nla_tracks):                     # imported NLA strips would blend every clip
        ad.nla_tracks.remove(tr)
    ad.action = act
    if hasattr(ad, "action_slot") and ad.action_slot is None and len(getattr(act, "slots", [])):
        ad.action_slot = act.slots[0]
    a, b = act.frame_range
    return act, float(a), float(b)


def rest_pose(arm):
    ad = arm.animation_data
    saved = ad.action if ad else None
    if ad:
        ad.action = None
    for pb in arm.pose.bones:
        pb.location = (0, 0, 0); pb.rotation_quaternion = (1, 0, 0, 0); pb.rotation_euler = (0, 0, 0); pb.scale = (1, 1, 1)
    bpy.context.view_layer.update()
    return saved


def mesh_world_verts(meshes, dg):
    out = []
    for o in meshes:
        e = o.evaluated_get(dg); me = e.data
        co = np.empty(len(me.vertices) * 3, np.float32); me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3); m = np.array(e.matrix_world)
        out.append(co @ m[:3, :3].T + m[:3, 3])
    return np.concatenate(out)


def bbox(points):
    return points.min(0), points.max(0)


def make_camera(scene, target, to_cam, projection, box_h, width, height, fill, focal):
    data = bpy.data.cameras.new("control_cam")
    cam = bpy.data.objects.new("control_cam", data); scene.collection.objects.link(cam); scene.camera = cam
    data.sensor_fit = "AUTO"; data.clip_start = 0.01; data.clip_end = 1000
    if projection == "ortho":
        data.type = "ORTHO"; data.ortho_scale = cameras.ortho_scale(box_h, width, height, fill); dist = 20.0
        info = {"type": "ortho", "ortho_scale": data.ortho_scale, "frame_height_world": cameras.ortho_height(box_h, fill)}
    else:
        data.type = "PERSP"; data.lens = focal; data.sensor_width = 36.0
        dist = cameras.persp_distance(box_h, focal, width, height, fill)
        info = {"type": "persp", "focal_mm": focal, "distance": dist}
    loc = Vector(target) + Vector(to_cam) * dist
    cam.location = loc
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = (Vector(target) - loc).to_track_quat("-Z", "Y")
    bpy.context.view_layer.update()
    return cam, info


# --- render passes ---------------------------------------------------------------------------------------------------

def emission_material(name, build):
    mat = bpy.data.materials.new(name); mat.use_nodes = True
    nt = mat.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial"); em = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    build(nt, em)
    return mat


def normal_material():
    def build(nt, em):
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        vt = nt.nodes.new("ShaderNodeVectorTransform"); vt.vector_type = "NORMAL"
        vt.convert_from = "WORLD"; vt.convert_to = "CAMERA"
        mul = nt.nodes.new("ShaderNodeVectorMath"); mul.operation = "MULTIPLY_ADD"
        mul.inputs[1].default_value = (0.5, 0.5, 0.5); mul.inputs[2].default_value = (0.5, 0.5, 0.5)
        nt.links.new(geo.outputs["Normal"], vt.inputs["Vector"])
        nt.links.new(vt.outputs["Vector"], mul.inputs[0])
        nt.links.new(mul.outputs["Vector"], em.inputs["Color"])
    return emission_material("control_normal", build)


def depth_material():
    def build(nt, em):
        cd = nt.nodes.new("ShaderNodeCameraData")
        nt.links.new(cd.outputs["View Z Depth"], em.inputs["Color"])
    return emission_material("control_depth", build)


def mannequin_material():
    mat = bpy.data.materials.new("control_mannequin"); mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.55, 0.55, 0.55, 1); bsdf.inputs["Roughness"].default_value = 0.6
    return mat


def setup_render(scene, width, height, engine, threads):
    if engine == "cycles":
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.use_denoising = False          # this build has no OpenImageDenoise (knowledge/tools/blender.md)
        scene.render.threads_mode = "FIXED"; scene.render.threads = threads
    else:
        scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = width, height, 100
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"; scene.view_settings.look = "None"
    scene.view_settings.exposure = 0; scene.view_settings.gamma = 1
    st = scene.render.image_settings
    if hasattr(st, "media_type"):
        st.media_type = "IMAGE"
    st.file_format = "OPEN_EXR"; st.color_mode = "RGBA"; st.color_depth = "32"
    world = bpy.data.worlds.new("control_world"); scene.world = world; world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.35, 0.35, 0.35, 1); bg.inputs["Strength"].default_value = 1.0
    sun_data = bpy.data.lights.new("control_sun", "SUN"); sun_data.energy = 3.0
    sun = bpy.data.objects.new("control_sun", sun_data); scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))


def set_samples(scene, n, filter_size):
    """n samples per pixel and a pixel filter this wide; one sample with a near-zero filter reads each pixel's centre."""
    if scene.render.engine == "CYCLES":
        scene.cycles.samples = n
        scene.cycles.filter_width = max(filter_size, 0.01)
        return
    if hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = n
    if hasattr(scene.render, "filter_size"):
        scene.render.filter_size = filter_size


def render_exr(scene, path, material):
    scene.view_layers[0].material_override = material
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = img.size
    px = np.empty(w * h * 4, np.float32); img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    Path(path).unlink()
    return np.flipud(px.reshape(h, w, 4))              # Blender's buffers run bottom-up


def unpremultiply(rgba):
    a = rgba[..., 3:4]
    return np.where(a > 1e-6, rgba[..., :3] / np.maximum(a, 1e-6), 0.0), rgba[..., 3]


def linear_to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(c, 1 / 2.4) - 0.055)


# --- keypoints -------------------------------------------------------------------------------------------------------

def frame_keypoints(scene, cam, arm, table, width, height, projection):
    world = np.array(arm.matrix_world)
    to_cam_ortho = np.array(cam.matrix_world.to_3x3() @ Vector((0, 0, 1))).astype(float)
    to_cam_ortho /= np.linalg.norm(to_cam_ortho)
    cam_loc = np.array(cam.matrix_world.translation)
    pts, vis, rows, out_of_frame = [], [], [], 0
    for i, p in enumerate(table["points"]):
        pb = arm.pose.bones[p["bone"]]; bone = arm.data.bones[p["bone"]]
        deform = np.array(pb.matrix @ bone.matrix_local.inverted())
        wp = keypoints.posed_point(np.array(bone.head_local), p["offset"], deform, world)
        ndc = world_to_camera_view(scene, cam, Vector(wp))
        x, y, depth = ndc.x * width, (1 - ndc.y) * height, ndc.z
        in_frame = 0 <= x < width and 0 <= y < height and depth > 0
        out_of_frame += not in_frame
        dot = None; visible = in_frame
        if p.get("facing") is not None:
            tc = to_cam_ortho if projection == "ortho" else (cam_loc - wp) / np.linalg.norm(cam_loc - wp)
            p2 = {**p, "world_facing": keypoints.posed_facing(p["facing"], deform, world)}
            ok, dot = keypoints.face_visible(p2, tc)
            visible = visible and ok
        pts.append((x, y)); vis.append(visible)
        rows.append({"index": i, "name": p["name"], "x": x, "y": y, "depth": depth, "in_frame": in_frame,
                     "visible": visible, "dot": dot, "world": [float(v) for v in wp]})
    return pts, vis, rows, out_of_frame


# --- main ------------------------------------------------------------------------------------------------------------

def set_time(scene, t):
    f = math.floor(t); scene.frame_set(int(f), subframe=t - f)


def pose_still(scene, arm, still, debug_pose, up):
    """The still's pose, used both for the depth range and for the render: the clip at `still`, plus, in tests only, an
    extra turn BONE:DEG[:x] about `up` (or world X) through the bone's head."""
    set_time(scene, still)
    if not debug_pose:
        return
    bone, deg, *axis = debug_pose.split(":")
    pb = arm.pose.bones[bone]; pb.rotation_mode = "QUATERNION"
    head = arm.matrix_world @ pb.head
    about = Vector((1, 0, 0)) if axis == ["x"] else Vector(up)
    turn = Matrix.Translation(head) @ Matrix.Rotation(math.radians(float(deg)), 4, about) @ Matrix.Translation(-head)
    pb.matrix = arm.matrix_world.inverted() @ turn @ arm.matrix_world @ pb.matrix
    bpy.context.view_layer.update()


def render_frame(scene, cam, arm, table, mats, near, far, outdir, stem, key, width, height, projection):
    pts, vis, rows, oof = frame_keypoints(scene, cam, arm, table, width, height, projection)
    pngio.write_png(outdir / "skeleton" / f"{stem}.png",
                    passes.draw_skeleton(pts, vis, table["limb_index"], table["colours_rgb"], height, width))
    set_samples(scene, 1, 0.0)
    d = render_exr(scene, outdir / f"_{stem}_d.exr", mats["depth"])
    z, alpha = unpremultiply(d)
    figure = alpha >= 0.5
    pngio.write_png(outdir / "depth" / f"{stem}.png", passes.encode_depth(z[..., 0], figure, near, far))
    n = render_exr(scene, outdir / f"_{stem}_n.exr", mats["normal"])
    nc, _ = unpremultiply(n)
    nv = nc * 2.0 - 1.0
    # The shader's camera space is the engine's own (Cycles: +Z into the scene). Seen surfaces face the camera, so
    # their median z sets the sign that gives the plan's convention, +Z toward the camera.
    z_sign = 1.0 if not figure.any() or np.median(nv[..., 2][figure]) >= 0 else -1.0
    nv[..., 2] *= z_sign
    pngio.write_png(outdir / "normal" / f"{stem}.png", passes.encode_normal(nv, figure))
    set_samples(scene, 16, 1.5)
    m = render_exr(scene, outdir / f"_{stem}_m.exr", mats["mannequin"])
    rgb, ma = unpremultiply(m)
    pngio.write_png(outdir / "mannequin" / f"{stem}.png", passes.composite_key(np.dstack([linear_to_srgb(rgb), ma]), key))
    return rows, oof, z_sign


def main():
    a_ = args()
    w, h = (int(v) for v in a_.size.lower().split("x"))
    table = keypoints.load_table(a_.table)
    arm, meshes, helpers = load_rig(a_.rig, table.get("armature"))
    if a_.debug_save_blend:                            # a .blend fixture holding the rig as loaded
        Path(a_.out).mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(a_.out).resolve() / "rig.blend"), copy=True)
    keypoints.check_bones(table, set(arm.data.bones.keys()))
    scene = bpy.context.scene
    act, ca, cb = set_clip(arm, a_.clip)
    if cb <= ca:
        raise Refusal(f"clip {a_.clip!r} spans {ca}..{cb}, shorter than one source frame")
    still = ca if a_.still_frame is None else a_.still_frame
    if not ca <= still <= cb:
        raise Refusal(f"still frame {still} outside the clip's {ca}..{cb}")
    src_fps = scene.render.fps / scene.render.fps_base
    times = timing.source_times(a_.frames, ca, cb, src_fps, a_.fps, loop=not a_.one_shot)

    saved = rest_pose(arm)                              # framing from the rest pose, once per character
    lo, hi = bbox(mesh_world_verts(meshes, bpy.context.evaluated_depsgraph_get()))
    target = (lo + hi) / 2; box_h = float(hi[2] - lo[2])
    arm.animation_data.action = saved
    if hasattr(arm.animation_data, "action_slot") and arm.animation_data.action_slot is None and len(saved.slots):
        arm.animation_data.action_slot = saved.slots[0]

    setup_render(scene, w, h, a_.engine, a_.threads)
    mats = {"depth": depth_material(), "normal": normal_material(), "mannequin": mannequin_material()}
    rot = np.array(arm.matrix_world.to_3x3())
    fwd, up = rot @ np.array(table["forward"], float), rot @ np.array(table["up"], float)
    key = KEYS[a_.key]
    out = Path(a_.out); out.mkdir(parents=True, exist_ok=True)
    report = {"blender": bpy.app.version_string, "rig": a_.rig, "table": a_.table, "clip": a_.clip,
              "clip_range": [ca, cb], "source_fps": src_fps, "fps": a_.fps, "loop": not a_.one_shot,
              "size": [w, h], "key": a_.key, "engine": a_.engine, "still_frame": still, "meshes": [o.name for o in meshes],
              "excluded_meshes": helpers, "framing": {"target": target.tolist(), "box_height": box_h, "fill": a_.fill},
              "source_times": times, "directions": {}}
    first = True
    for name in a_.directions.split(","):
        theta = cameras.direction(name)
        tc = cameras.to_camera(fwd, up, theta, a_.elevation)
        for o in [o for o in scene.objects if o.type == "CAMERA"]:
            bpy.data.objects.remove(o)
        cam, cam_info = make_camera(scene, target, tc, a_.projection, box_h, w, h, a_.fill, a_.focal)
        cam_inv = np.array(cam.matrix_world.inverted())
        depths = []
        for t in times + [None]:                          # one range per clip and camera, the still (as posed) included
            set_time(scene, t) if t is not None else pose_still(scene, arm, still, a_.debug_pose, up)
            v = mesh_world_verts(meshes, bpy.context.evaluated_depsgraph_get())
            depths.append(-(v @ cam_inv[:3, :3].T + cam_inv[:3, 3])[:, 2])
        near, far, zmin, zmax = passes.clip_range(depths)
        d_out = out / name
        for sub in PASSES:
            (d_out / sub).mkdir(parents=True, exist_ok=True)
        for sub in PASSES:
            (d_out / "still" / sub).mkdir(parents=True, exist_ok=True)
        frames, oof_counts, z_signs, t0 = [], [], set(), time.time()
        for k, t in enumerate(times):
            set_time(scene, t)
            rows, oof, zs = render_frame(scene, cam, arm, table, mats, near, far, d_out, f"f_{k:04d}", key, w, h, a_.projection)
            frames.append({"k": k, "source_time": t, "out_of_frame": oof, "points": rows}); oof_counts.append(oof)
            z_signs.add(zs)
            if a_.debug_raise and first:
                raise RuntimeError("debug-raise: injected after the first frame")
            first = False
        pose_still(scene, arm, still, a_.debug_pose, up)
        srows, soof, _ = render_frame(scene, cam, arm, table, mats, near, far, d_out / "still", "still", key, w, h,
                                   a_.projection)
        for sub in PASSES:                                # render_frame writes still/<pass>/still.png; flatten
            src = d_out / "still" / sub / "still.png"
            src.rename(d_out / "still" / f"{sub}.png"); (d_out / "still" / sub).rmdir()
        (d_out / "keypoints.json").write_text(json.dumps({"direction": name, "frames": frames}, indent=1))
        (d_out / "still" / "keypoints.json").write_text(json.dumps({"direction": name, "source_time": still,
                                                                    "debug_pose": a_.debug_pose, "points": srows,
                                                                    "out_of_frame": soof}, indent=1))
        report["directions"][name] = {"theta": theta, "elevation": a_.elevation, "to_camera": tc.tolist(),
                                      "camera": cam_info, "camera_location": list(cam.location),
                                      "near": near, "far": far, "z_min": zmin, "z_max": zmax,
                                      "out_of_frame": oof_counts, "normal_z_signs": sorted(z_signs),
                                      "render_seconds": round(time.time() - t0, 1)}
    (out / "report.json").write_text(json.dumps(report, indent=1))
    print("CONTROL_RENDER_DONE")


if __name__ == "__main__":
    try:
        main()
    except (Refusal, keypoints.TableError) as e:
        print(f"CONTROL_RENDER_REFUSED: {e}")
        sys.exit(2)
