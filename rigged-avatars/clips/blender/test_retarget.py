"""Retarget tests on synthetic sources, run inside Blender on `ai2`:

    blender -b --python-exit-code 1 --python test_retarget.py -- --rig RIG.json --work DIR

Each case builds a small source rig (hips height 1.0 m, a T-pose arm 45 degrees or more off the target's
A-pose arm), exports it as a glb, retargets it in a fresh Blender process and reads the clip glb back with
the standard-library reader."""
import json
import math
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import bpy  # noqa: E402
from mathutils import Matrix, Quaternion, Vector  # noqa: E402

import common  # noqa: E402
import gltf  # noqa: E402

ARGS = common.args()
RIG = ARGS["rig"]
WORK = Path(ARGS["work"])
SRC_BONES = {
    # name: (head, tail, parent), Blender coordinates, facing -Y, ground at z = 0
    "Hips": ((0, 0, 1.0), (0, 0, 1.1), None),
    "Spine": ((0, 0, 1.1), (0, 0, 1.5), "Hips"),
    "LUpArm": ((0.2, 0, 1.45), (0.5, 0, 1.45), "Spine"),
    "LLowArm": ((0.5, 0, 1.45), (0.75, 0, 1.45), "LUpArm"),
    "LThigh": ((0.1, 0, 1.0), (0.1, 0, 0.5), "Hips"),
    "LCalf": ((0.1, 0, 0.5), (0.1, 0, 0.08), "LThigh"),
    "LFoot": ((0.1, 0, 0.08), (0.1, -0.12, 0.01), "LCalf"),
    "LBall": ((0.1, -0.12, 0.01), (0.1, -0.18, 0.01), "LFoot"),
    "RThigh": ((-0.1, 0, 1.0), (-0.1, 0, 0.5), "Hips"),
    "RCalf": ((-0.1, 0, 0.5), (-0.1, 0, 0.08), "RThigh"),
    "RFoot": ((-0.1, 0, 0.08), (-0.1, -0.12, 0.01), "RCalf"),
    "RBall": ((-0.1, -0.12, 0.01), (-0.1, -0.18, 0.01), "RFoot"),
}
MAPPED = {"pelvis": "Hips", "spine_01": "Spine", "upperarm_l": "LUpArm", "lowerarm_l": "LLowArm",
          "thigh_l": "LThigh", "calf_l": "LCalf", "foot_l": "LFoot", "ball_l": "LBall",
          "thigh_r": "RThigh", "calf_r": "RCalf", "foot_r": "RFoot", "ball_r": "RBall"}
FRAMES = 10


def to_gltf(v):
    return (v[0], v[2], -v[1])


def write_map(path):
    rig = common.load_json(RIG)
    bones = {}
    for name in rig:
        if name in MAPPED:
            bones[name] = {"policy": "map", "source": MAPPED[name]}
        elif name == "Root":
            bones[name] = {"policy": "root"}
        else:
            bones[name] = {"policy": "follow"}
    common.write_json(path, {"id": "synthetic", "hips": "Hips", "bones": bones,
                             "feet": {"foot_l": "LFoot", "ball_l": "LBall", "foot_r": "RFoot", "ball_r": "RBall"}})


def build_source(path, animate, lift=0.0, frames=FRAMES):
    """A source rig exported to `path`; `animate(obj)` keys it over FRAMES frames."""
    common.empty_scene()
    data = bpy.data.armatures.new("Src")
    obj = bpy.data.objects.new("Src", data)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    for name, (head, tail, parent) in SRC_BONES.items():
        eb = data.edit_bones.new(name)
        eb.head = Vector(head) + Vector((0, 0, lift))
        eb.tail = Vector(tail) + Vector((0, 0, lift))
        if parent:
            eb.parent = data.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    for pb in obj.pose.bones:
        pb.rotation_mode = "QUATERNION"
    action = bpy.data.actions.new("case")
    obj.animation_data_create()
    obj.animation_data.action = action
    animate(obj)
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 0, frames
    bpy.context.scene.render.fps = 30
    obj.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True,
                              export_animation_mode="ACTIONS")
    return obj


def key_world_offset(obj, bone, frame, delta):
    """Key `bone`'s location so its head moves by the world vector `delta`."""
    pb = obj.pose.bones[bone]
    pb.location = obj.data.bones[bone].matrix_local.to_3x3().inverted() @ Vector(delta)
    pb.keyframe_insert("location", frame=frame)


def source_world_dir(obj, bone, child, frame):
    bpy.context.scene.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    a = ev.matrix_world @ ev.pose.bones[bone].head
    b = ev.matrix_world @ ev.pose.bones[child].head
    return to_gltf(b - a)


def retarget(name, root_mode="in_place", foot_lock=False, loop=False):
    out = WORK / f"{name}.clip.glb"
    report = WORK / f"{name}.report.json"
    cmd = [bpy.app.binary_path, "-b", "--python-exit-code", "1", "--python", str(HERE / "retarget.py"), "--",
           "--rig", RIG, "--map", str(WORK / "map.json"), "--source", str(WORK / f"{name}.src.glb"),
           "--action", "case", "--out", str(out), "--name", name, "--root-mode", root_mode, "--report", str(report),
           "--foot-lock", "1" if foot_lock else "0", "--loop", "1" if loop else "0"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc, out, report


def angle(a, b):
    na, nb = math.sqrt(sum(c * c for c in a)), math.sqrt(sum(c * c for c in b))
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b)) / (na * nb)))))


def positions(path, frame, *bones):
    doc, binary = gltf.read_glb(path)
    anim = gltf.Animation(doc, binary, 0)
    world = gltf.world_matrices(doc, anim, frame / 30.0)
    idx = {n.get("name"): i for i, n in enumerate(doc["nodes"])}
    return [gltf.position(world[idx[b]]) for b in bones]


class Retarget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        WORK.mkdir(parents=True, exist_ok=True)
        write_map(WORK / "map.json")

    def run_case(self, name, animate, root_mode="in_place", lift=0.0):
        obj = build_source(WORK / f"{name}.src.glb", animate, lift)
        proc, out, report = retarget(name, root_mode)
        return obj, proc, out, report

    def assertRan(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-1500:])
        self.assertIn(common.DONE, proc.stdout)
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)

    def test_arm_motion_is_transferred_with_rest_alignment(self):
        axis = Vector((0, 0, 1))

        def animate(obj):
            pb = obj.pose.bones["LUpArm"]
            for f, deg in ((0, 0.0), (FRAMES, 90.0)):
                pb.rotation_quaternion = Quaternion(axis, math.radians(deg))
                pb.keyframe_insert("rotation_quaternion", frame=f)

        obj, proc, out, _ = self.run_case("arm", animate)
        self.assertRan(proc)
        # the source and target rest arms differ by this much; a local-rotation copy would be off by about as much
        rig = common.load_json(RIG)
        t_rest = to_gltf(Vector(rig["lowerarm_l"]["head"]["default_position"]) - Vector(rig["upperarm_l"]["head"]["default_position"]))
        s_rest = source_world_dir(obj, "LUpArm", "LLowArm", 0)
        self.assertGreater(angle(t_rest, s_rest), 40.0)
        for f in (0, 5, FRAMES):
            s = source_world_dir(obj, "LUpArm", "LLowArm", f)
            a, b = positions(out, f, "upperarm_l", "lowerarm_l")
            t = [y - x for x, y in zip(a, b)]
            self.assertLess(angle(s, t), 2.0, f"frame {f}: source {s} target {t}")
        doc, _ = gltf.read_glb(out)
        self.assertEqual(len(doc["animations"]), 1)
        self.assertEqual(doc["animations"][0]["name"], "arm")
        self.assertIn("Human.rig", [n.get("name") for n in doc["nodes"]])
        self.assertEqual(doc["animations"][0].get("extras", {}).get("frame_end"), FRAMES)

    def test_only_pelvis_is_translated(self):
        def animate(obj):
            for f, d in ((0, 0.0), (FRAMES, 0.05)):
                key_world_offset(obj, "LCalf", f, (0, d, 0))
                key_world_offset(obj, "Hips", f, (0, 0, -d))

        _, proc, out, _ = self.run_case("knee", animate)
        self.assertRan(proc)
        doc, _ = gltf.read_glb(out)
        moved = sorted({doc["nodes"][c["target"]["node"]]["name"] for c in doc["animations"][0]["channels"]
                        if c["target"]["path"] in ("translation", "scale")})
        self.assertEqual(moved, ["pelvis"])

    def test_pelvis_drop_scales_by_hip_height(self):
        def animate(obj):
            for f, d in ((0, 0.0), (FRAMES, -0.5)):
                key_world_offset(obj, "Hips", f, (0, 0, d))

        _, proc, out, report = self.run_case("drop", animate)
        self.assertRan(proc)
        (p0,), (p1,) = positions(out, 0, "pelvis"), positions(out, FRAMES, "pelvis")
        hip = json.loads(report.read_text())["hip_ratio"]
        self.assertAlmostEqual(hip, 0.8743, places=3)
        self.assertAlmostEqual(p1[1] - p0[1], -0.5 * 0.8743, delta=0.01)

    def test_in_place_removes_travel_and_records_it(self):
        def animate(obj):
            for f, d in ((0, 0.0), (FRAMES, -1.2)):
                key_world_offset(obj, "Hips", f, (0, d, 0))

        _, proc, out, report = self.run_case("travel", animate)
        self.assertRan(proc)
        drift = max(math.hypot(p[0] - q[0], p[2] - q[2])
                    for (p,), (q,) in ((positions(out, f, "pelvis"), positions(out, 0, "pelvis")) for f in range(FRAMES + 1)))
        self.assertLess(drift, 0.05)
        self.assertAlmostEqual(json.loads(report.read_text())["root_track"]["travel_m"], 1.2 * 0.8743, delta=0.01)

    def test_root_motion_keeps_travel(self):
        def animate(obj):
            for f, d in ((0, 0.0), (FRAMES, -1.2)):
                key_world_offset(obj, "Hips", f, (0, d, 0))

        _, proc, out, _ = self.run_case("travel_rm", animate, root_mode="root_motion")
        self.assertRan(proc)
        (p0,), (p1,) = positions(out, 0, "pelvis"), positions(out, FRAMES, "pelvis")
        self.assertAlmostEqual(p1[2] - p0[2], 1.2 * 0.8743, delta=0.01)  # forward is +Z in glTF

    def test_foot_lock_holds_a_sliding_stance_foot(self):
        def animate(obj):
            pb = obj.pose.bones["LThigh"]
            for f, deg in ((0, -10.0), (FRAMES, 10.0)):
                pb.rotation_quaternion = Quaternion(Vector((1, 0, 0)), math.radians(deg))
                pb.keyframe_insert("rotation_quaternion", frame=f)

        build_source(WORK / "slide.src.glb", animate)
        spans = {}
        for lock in (False, True):
            # root motion: the ground stands still, so a sliding stance foot is a skate to remove
            proc, out, report = retarget("slide", root_mode="root_motion", foot_lock=lock)
            self.assertRan(proc)
            balls = [positions(out, f, "ball_l")[0] for f in range(FRAMES + 1)]
            spans[lock] = max(math.hypot(p[0] - q[0], p[2] - q[2]) for p in balls for q in balls)
            ran = json.loads(report.read_text())["foot_lock"]
            self.assertEqual(ran["ran"], lock)
        self.assertGreater(spans[False], 0.10, spans)
        self.assertLess(spans[True], 0.01, spans)

    def test_in_place_foot_lock_holds_the_foot_on_the_moving_ground(self):
        # the same backward-sliding stance foot, in place: it is the walk's ground moving under it, so the
        # lock holds it still in the ground's frame, at the move speed the retarget measures
        def animate(obj):
            pb = obj.pose.bones["LThigh"]
            for f, deg in ((0, -10.0), (FRAMES, 10.0)):
                pb.rotation_quaternion = Quaternion(Vector((1, 0, 0)), math.radians(deg))
                pb.keyframe_insert("rotation_quaternion", frame=f)

        build_source(WORK / "slide_ip.src.glb", animate)
        proc, out, report = retarget("slide_ip", root_mode="in_place", foot_lock=True)
        self.assertRan(proc)
        speed = json.loads(report.read_text())["foot_lock"]["move_speed_mps"]
        self.assertGreater(speed, 0.3)
        ground = [positions(out, f, "ball_l")[0] for f in range(FRAMES + 1)]
        ground = [(p[0], p[2] + speed * f / 30.0) for f, p in enumerate(ground)]
        span = max(math.dist(p, q) for p in ground for q in ground)
        self.assertLess(span, 0.02, (speed, span))

    def test_target_is_mpfbs_rig_and_survives_export(self):
        rig = common.load_json(RIG)
        common.empty_scene()
        obj, _ = common.build_target(RIG)
        self.assertEqual(obj.name, "Human.rig")
        self.assertEqual(len(obj.data.bones), 53)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        for eb in obj.data.edit_bones:
            self.assertAlmostEqual(eb.roll, rig[eb.name]["roll"], places=4, msg=eb.name)
            self.assertEqual(eb.parent.name if eb.parent else "", rig[eb.name]["parent"], eb.name)
        bpy.ops.object.mode_set(mode="OBJECT")
        # the arm case's clip carries the same skeleton: its rest heads are the rig file's
        doc, binary = gltf.read_glb(WORK / "arm.clip.glb")
        world = gltf.world_matrices(doc, None, 0.0)
        idx = {n.get("name"): i for i, n in enumerate(doc["nodes"])}
        for name, spec in rig.items():
            want = to_gltf(spec["head"]["default_position"])
            got = gltf.position(world[idx[name]])
            self.assertLess(math.dist(want, got), 1e-4, name)

    def test_lock_holds_stance_at_the_targets_ground_clearance(self):
        # the source stands 1.5 cm into its ground (inside the 2 cm tolerance); locked balls sit at 9.5 mm
        def animate(obj):
            pb = obj.pose.bones["LThigh"]
            for f, deg in ((0, -5.0), (FRAMES, 5.0)):
                pb.rotation_quaternion = Quaternion(Vector((1, 0, 0)), math.radians(deg))
                pb.keyframe_insert("rotation_quaternion", frame=f)

        build_source(WORK / "sunk.src.glb", animate, lift=-0.015)
        proc, out, _ = retarget("sunk", root_mode="root_motion", foot_lock=True)
        self.assertRan(proc)
        heights = [positions(out, f, "ball_l")[0][1] - (-0.8183) for f in range(FRAMES + 1)]
        # 4 mm: where the straightened leg cannot quite reach the goal, the ball stays up to 3 mm high;
        # without the clearance rule the balls sit about 14 mm off it
        self.assertLess(max(abs(h - 0.0095) for h in heights), 0.004, heights)

    def test_a_stance_across_a_loops_seam_is_held_as_one(self):
        # 20 frames: the left foot planted for frames 16-20 and 0-4 (sliding with the thigh), swung up between
        n = 20

        def animate(obj):
            thigh, calf = obj.pose.bones["LThigh"], obj.pose.bones["LCalf"]
            for f, t_deg, c_deg in ((0, 0, 0), (4, 4, 0), (7, 0, 70), (13, -2, 70), (16, -4, 0), (20, 0, 0)):
                thigh.rotation_quaternion = Quaternion(Vector((1, 0, 0)), math.radians(t_deg))
                thigh.keyframe_insert("rotation_quaternion", frame=f)
                calf.rotation_quaternion = Quaternion(Vector((1, 0, 0)), math.radians(c_deg))
                calf.keyframe_insert("rotation_quaternion", frame=f)
            for fc in obj.animation_data.action.layers[0].strips[0].channelbags[0].fcurves:
                for kp in fc.keyframe_points:
                    kp.interpolation = "LINEAR"

        build_source(WORK / "seam.src.glb", animate, frames=n)
        proc, out, report = retarget("seam", root_mode="root_motion", foot_lock=True, loop=True)
        self.assertRan(proc)
        stance = [positions(out, f, "ball_l")[0] for f in list(range(0, 5)) + list(range(16, n + 1))]
        spread = max(math.hypot(p[0] - q[0], p[2] - q[2]) for p in stance for q in stance)
        self.assertLess(spread, 0.005, spread)

    def test_source_off_its_ground_is_refused(self):
        _, proc, _, _ = self.run_case("lifted", lambda obj: None, lift=0.1)
        self.assertEqual(proc.returncode, 3, proc.stdout[-800:])
        self.assertIn("from the ground", proc.stdout)


if __name__ == "__main__":
    unittest.main(argv=["test_retarget"], exit=False).result.wasSuccessful() or sys.exit(1)
