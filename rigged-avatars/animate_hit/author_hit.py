"""WI 2901 spike: one hit reaction keyed by script on the UAL1 rig, starting from Punch_Jab's guard.

    blender -b --python-exit-code 1 --python author_hit.py -- RIG.glb KEYS.json OUT.blend OUT.json [HITS.blend:ACTION]

KEYS.json holds the action's name and its channels, each a list of [frame, value...] keys, interpolated by a monotone
cubic (no overshoot between keys). Frames are 0..32 and the guard is Punch_Jab frame 0. The rig faces -Y, so +Y is
away from the blow. Channels, all as offsets from the guard unless named absolute:
- pelvis: metres in y, z; lean: degrees the spine tips back, shared over spine_01..03; twist: degrees of spine yaw;
- head: degrees the neck and head tip back, shared 1:2; head_turn: degrees of head yaw;
- foot_l, foot_r: metres in y, z;
- hand_l, hand_r: absolute x, y, z in armature space; elbow: 0 keeps the guard's elbow side, 1 points elbows back.
Legs and arms are solved by two-bone IK; the feet keep the guard's orientation and the hands their bend on the forearm.

OUT.json has every frame's head, hand and foot positions, the IK clamps, and the same positions for HITS.blend's
ACTION, for comparison.
"""
import json
import math
import sys

import bpy
from mathutils import Matrix, Vector

FRAMES = 33
GUARD = ("Punch_Jab", 0)
TRACK = ("pelvis", "spine_03", "Head", "hand_l", "hand_r", "foot_l", "foot_r")


def monotone(keys, x):
    """Fritsch-Carlson cubic through (frame, value) keys; the ends hold."""
    xs, ys = [k[0] for k in keys], [k[1] for k in keys]
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    d = [(ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) for i in range(len(xs) - 1)]
    m = [0.0] + [0.0 if d[i - 1] * d[i] <= 0 else 2 * d[i - 1] * d[i] / (d[i - 1] + d[i]) for i in range(1, len(d))] + [0.0]
    i = max(j for j in range(len(d)) if xs[j] <= x)
    h = xs[i + 1] - xs[i]
    t = (x - xs[i]) / h
    return ((1 + 2 * t) * (1 - t) ** 2 * ys[i] + t * (1 - t) ** 2 * h * m[i]
            + t * t * (3 - 2 * t) * ys[i + 1] + t * t * (t - 1) * h * m[i + 1])


def at(keys, f):
    return [monotone([(k[0], k[c]) for k in keys], f) for c in range(1, len(keys[0]))]


class Rig:
    def __init__(self, arm):
        self.arm, self.pb = arm, arm.pose.bones

    def update(self):
        bpy.context.view_layer.update()

    def head(self, name):
        return self.pb[name].matrix.translation.copy()

    def turn(self, name, rot):
        """Rotate a bone about its own head by an armature-space rotation matrix."""
        p = self.head(name)
        self.pb[name].matrix = Matrix.Translation(p) @ rot.to_4x4() @ Matrix.Translation(-p) @ self.pb[name].matrix
        self.update()

    def limb(self, upper, lower, end, target, pole):
        """Two-bone IK by the shortest turns; returns how far the target was out of reach."""
        a = self.head(upper)
        l1, l2 = (self.head(lower) - a).length, (self.head(end) - self.head(lower)).length
        to = target - a
        reach = min(to.length, 0.995 * (l1 + l2))
        over = to.length - reach
        u = to.normalized()
        side = (pole - pole.dot(u) * u).normalized()
        cos = max(-1.0, min(1.0, (l1 * l1 + reach * reach - l2 * l2) / (2 * l1 * reach)))
        mid = a + l1 * (cos * u + math.sqrt(1 - cos * cos) * side)
        self.turn(upper, (self.head(lower) - a).rotation_difference(mid - a).to_matrix())
        b = self.head(lower)
        self.turn(lower, (self.head(end) - b).rotation_difference(a + reach * u - b).to_matrix())
        return over


def use(arm, act):
    ad = arm.animation_data
    ad.action = act
    if act is not None and ad.action_slot is None and len(act.slots):
        ad.action_slot = act.slots[0]


def rest(arm):
    for pb in arm.pose.bones:
        pb.location = (0, 0, 0); pb.rotation_quaternion = (1, 0, 0, 0); pb.scale = (1, 1, 1)


def positions(rig):
    return {n: [round(v, 4) for v in rig.head(n)] for n in TRACK}


def main():
    path, keys_path, out_blend, out_json, *against = sys.argv[sys.argv.index("--") + 1:]
    spec = json.load(open(keys_path))
    ch = spec["channels"]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    scene = bpy.context.scene
    if scene.render.fps / scene.render.fps_base != 24:
        raise SystemExit(f"scene fps {scene.render.fps}, expected 24")
    arm = next(o for o in scene.objects if o.type == "ARMATURE")
    ad = arm.animation_data or arm.animation_data_create()
    for tr in list(ad.nla_tracks):
        ad.nla_tracks.remove(tr)
    if any(pb.rotation_mode != "QUATERNION" for pb in arm.pose.bones):
        raise SystemExit("a bone is not quaternion-keyed")
    rig = Rig(arm)
    rest(arm)
    use(arm, bpy.data.actions[GUARD[0]])
    scene.frame_set(GUARD[1])
    rig.update()
    basis = {pb.name: pb.matrix_basis.copy() for pb in arm.pose.bones}
    pos = {n.name: n.matrix.translation.copy() for n in arm.pose.bones}
    foot_rot = {s: arm.pose.bones[f"foot_{s}"].matrix.to_3x3() for s in "lr"}
    use(arm, None)

    poles = {}
    for s in "lr":
        for up, lo, en in ((f"thigh_{s}", f"calf_{s}", f"foot_{s}"), (f"upperarm_{s}", f"lowerarm_{s}", f"hand_{s}")):
            poles[up] = (pos[lo] - (pos[up] + pos[en]) / 2).normalized()

    act = bpy.data.actions.new(spec["name"])
    act.use_fake_user = True
    frames, last = [], {}
    for f in range(FRAMES):
        for pb in arm.pose.bones:
            pb.matrix_basis = basis[pb.name]
        rig.update()
        v = {n: at(k, f) for n, k in ch.items()}
        pel = arm.pose.bones["pelvis"]
        pel.matrix = Matrix.Translation((0, *v["pelvis"])) @ pel.matrix
        rig.update()
        for n in ("spine_01", "spine_02", "spine_03"):
            rig.turn(n, Matrix.Rotation(math.radians(v["twist"][0] / 3), 3, "Z")
                     @ Matrix.Rotation(math.radians(-v["lean"][0] / 3), 3, "X"))
        for n, share in (("neck_01", 1 / 3), ("Head", 2 / 3)):
            rig.turn(n, Matrix.Rotation(math.radians(share * v["head_turn"][0]), 3, "Z")
                     @ Matrix.Rotation(math.radians(-share * v["head"][0]), 3, "X"))
        over = {}
        for s in "lr":
            target = pos[f"foot_{s}"] + Vector((0, *v[f"foot_{s}"]))
            over[f"foot_{s}"] = rig.limb(f"thigh_{s}", f"calf_{s}", f"foot_{s}", target, poles[f"thigh_{s}"])
            rig.turn(f"foot_{s}", foot_rot[s] @ arm.pose.bones[f"foot_{s}"].matrix.to_3x3().inverted())
            back = Vector((0.35 if s == "l" else -0.35, 1.0, -0.2)).normalized()
            pole = poles[f"upperarm_{s}"].lerp(back, v["elbow"][0]).normalized()
            over[f"hand_{s}"] = rig.limb(f"upperarm_{s}", f"lowerarm_{s}", f"hand_{s}", Vector(v[f"hand_{s}"]), pole)
        frames.append({"f": f, **positions(rig), "over": {k: round(o, 4) for k, o in over.items() if o > 1e-4}})
        arm.animation_data.action = act
        for pb in arm.pose.bones:
            q = pb.rotation_quaternion.copy()
            if pb.name in last and q.dot(last[pb.name]) < 0:
                q.negate()
            pb.rotation_quaternion = last[pb.name] = q
            for p in ("location", "rotation_quaternion", "scale"):
                pb.keyframe_insert(p, frame=f)
        use(arm, None)
    if tuple(act.frame_range) != (0.0, FRAMES - 1.0):
        raise SystemExit(f"frame range {tuple(act.frame_range)}")

    report = {"name": spec["name"], "frames": frames, "against": None}
    if against:
        blend, name = against[0].rsplit(":", 1)
        with bpy.data.libraries.load(blend) as (src, dst):
            if name not in src.actions:
                raise SystemExit(f"{name} not in {blend}")
            dst.actions = [name]
        rest(arm)
        use(arm, dst.actions[0])
        rows = []
        for f in range(FRAMES):
            scene.frame_set(f)
            rig.update()
            rows.append({"f": f, **positions(rig)})
        report["against"] = {"name": name, "frames": rows}
        use(arm, None)
        bpy.data.actions.remove(dst.actions[0])
    bpy.ops.wm.save_as_mainfile(filepath=out_blend)
    with open(out_json, "w") as fh:
        json.dump(report, fh, indent=1)
    print("AUTHOR_DONE")


main()
