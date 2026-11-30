"""Retarget one action of a source glb onto `Human.rig` and export it as a clip glb.

    blender -b --python-exit-code 1 --python retarget.py -- --rig RIG.json --map MAP.json \
        --source SRC.glb --action NAME --out CLIP.glb --name SET_NAME --root-mode in_place|root_motion \
        [--fps 30] [--move-speed M_PER_S] [--foot-lock 1] [--loop 1] [--report REPORT.json]

Per frame, each mapped target bone takes the source bone's world rotation relative to the source's rest,
applied to the target's rest aligned onto the source's rest directions; `aim` bones point along the source
bone instead. Only `pelvis` is translated, by the source hip's offset scaled by the hip-height ratio; an
in-place clip loses its horizontal travel. The report records the travel either way, in glTF axes (x, and
z forward). The keys are written directly as
bone-local values, so no constraint or bake operator is involved.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

import common  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from maps import validate_map  # noqa: E402

FEET = (("thigh_l", "calf_l", "foot_l", "ball_l"), ("thigh_r", "calf_r", "foot_r", "ball_r"))
CONTACT_HEIGHT_M = 0.05
GROUND_TOLERANCE_M = 0.02


def rot3(m):
    return m.to_3x3().normalized()


def min_rotation(a, b):
    """The smallest rotation taking direction `a` onto direction `b`, as a 3x3 matrix."""
    return a.normalized().rotation_difference(b.normalized()).to_matrix()


def source_ground_refusal(src, feet_bones):
    """Why the source's rest feet are not on its ground (z = 0), or None."""
    lowest = min((src.matrix_world @ src.data.bones[b].head_local).z for b in feet_bones)
    if abs(lowest) > GROUND_TOLERANCE_M:
        return f"source rest feet are {lowest:.4f} m from the ground (z = 0); limit {GROUND_TOLERANCE_M} m"
    return None


class Retarget:
    def __init__(self, tgt, src, mapping):
        self.tgt, self.src, self.map = tgt, src, mapping
        yaw = math.radians(mapping.get("source_yaw_deg", 0.0))
        self.G = Matrix.Rotation(yaw, 3, "Z")
        self.order = [b.name for b in tgt.data.bones if b.parent is None]
        stack = list(self.order)
        self.order = []
        while stack:
            name = stack.pop(0)
            self.order.append(name)
            stack[0:0] = [c.name for c in tgt.data.bones[name].children]
        self.rest = {b.name: b.matrix_local.copy() for b in tgt.data.bones}
        self.entries = mapping["bones"]
        self.aligned = {}
        for name in self.order:
            e = self.entries[name]
            r_rest = rot3(self.rest[name])
            if e["policy"] in ("map", "aim"):
                s_dir = self.G @ (rot3(common.rest_world(src, e["source"])) @ Vector((0, 1, 0)))
                t_dir = r_rest @ Vector((0, 1, 0))
                self.aligned[name] = min_rotation(t_dir, s_dir) @ r_rest
            else:
                self.aligned[name] = r_rest
        self.s_rest_inv = {e["source"]: rot3(common.rest_world(src, e["source"])).inverted()
                           for e in self.entries.values() if e["policy"] in ("map", "aim")}
        hips = mapping["hips"]
        self.s_hip_rest = src.matrix_world @ src.data.bones[hips].head_local
        self.ratio = self.rest["pelvis"].translation.z - self.ground_z()
        self.ratio /= self.s_hip_rest.z
        self.hips = hips

    def ground_z(self):
        root = self.tgt.data.bones["Root"]
        return root.tail_local.z

    def pose_frame(self, frame, root_mode):
        """Armature-space rotations of every target bone, the pelvis offset kept, and its horizontal part."""
        bpy.context.scene.frame_set(frame)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        src_eval = self.src.evaluated_get(depsgraph)
        world = {}
        for name in self.order:
            e = self.entries[name]
            parent = self.tgt.data.bones[name].parent
            if e["policy"] == "map":
                pb = src_eval.pose.bones[e["source"]]
                r_s = rot3(src_eval.matrix_world @ pb.matrix)
                world[name] = self.G @ r_s @ self.s_rest_inv[e["source"]] @ self.G.inverted() @ self.aligned[name]
            elif e["policy"] == "aim":
                pb = src_eval.pose.bones[e["source"]]
                s_dir = self.G @ (rot3(src_eval.matrix_world @ pb.matrix) @ Vector((0, 1, 0)))
                a_dir = self.aligned[name] @ Vector((0, 1, 0))
                world[name] = min_rotation(a_dir, s_dir) @ self.aligned[name]
            elif parent is None:
                world[name] = rot3(self.rest[name])
            else:
                world[name] = world[parent.name] @ rot3(self.rest[parent.name]).inverted() @ rot3(self.rest[name])
        hip_now = src_eval.matrix_world @ src_eval.pose.bones[self.hips].head
        offset = self.G @ (hip_now - self.s_hip_rest) * self.ratio
        horizontal = Vector((offset.x, offset.y, 0.0))
        if root_mode == "in_place":
            offset = Vector((0.0, 0.0, offset.z))
        return world, offset, horizontal

    def heads(self, world, offset):
        """Armature-space head of every bone for the given rotations and pelvis offset."""
        heads = {}
        for name in self.order:
            bone = self.tgt.data.bones[name]
            if bone.parent is None:
                heads[name] = self.rest[name].translation.copy()
                continue
            p = bone.parent.name
            local = rot3(self.rest[p]).inverted() @ (self.rest[name].translation - self.rest[p].translation)
            heads[name] = heads[p] + world[p] @ local
            if name == "pelvis":
                heads[name] = heads[name] + offset
        return heads

    def basis(self, world, offset):
        """Bone-local rotations (and the pelvis location) that give `world` and `offset`."""
        rots, loc = {}, None
        for name in self.order:
            bone = self.tgt.data.bones[name]
            r_rest = rot3(self.rest[name])
            if bone.parent is None:
                expected = r_rest
            else:
                p = bone.parent.name
                expected = world[p] @ rot3(self.rest[p]).inverted() @ r_rest
            rots[name] = (expected.inverted() @ world[name]).to_quaternion()
            if name == "pelvis":
                loc = r_rest.inverted() @ offset
        return rots, loc


def two_bone(hip, knee, ankle, goal):
    """New knee position for the leg hip-knee-ankle reaching `goal`, in the plane of the current bend."""
    l1, l2 = (knee - hip).length, (ankle - knee).length
    to_goal = goal - hip
    d = max(min(to_goal.length, l1 + l2 - 1e-5), abs(l1 - l2) + 1e-5)
    axis = to_goal.normalized()
    bend = (knee - hip) - axis * (knee - hip).dot(axis)
    bend = bend.normalized() if bend.length > 1e-8 else axis.orthogonal().normalized()
    a = (l1 * l1 + d * d - l2 * l2) / (2 * d)
    h = math.sqrt(max(l1 * l1 - a * a, 0.0))
    return hip + axis * a + bend * h, hip + axis * d


def stance_speed(rt, poses, fps, forward):
    """An in-place clip's move speed from its unlocked pose: the mean backward speed of each ball over
    frame pairs where it is low on both and moving backward, averaged over the feet (0 without stance)."""
    per_foot = []
    for leg in FEET:
        ball = leg[3]
        speeds = []
        for k in range(len(poses) - 1):
            p, q = poses[k]["heads"][ball], poses[k + 1]["heads"][ball]
            v = (q - p) * fps
            low = p.z - rt.ground_z() < CONTACT_HEIGHT_M and q.z - rt.ground_z() < CONTACT_HEIGHT_M
            if low and v.dot(forward) < 0:
                speeds.append(-v.dot(forward))
        if speeds:
            per_foot.append(sum(speeds) / len(speeds))
    return sum(per_foot) / len(per_foot) if per_foot else 0.0


def foot_lock(rt, poses, fps, move_speed, forward, loop=False, duplicated=True):
    """Hold each stance ball still on the ground (the moving ground, for in-place clips) at its rest
    clearance, and solve thigh and calf to reach it; the foot keeps its world rotation. In a looping clip
    a stance that crosses the seam is one stance, its time unwrapped across the seam: by n - 1 frames
    when the last frame repeats the first, by n when the loop wraps from its last frame to its first."""
    n = len(poses)
    period = n - 1 if duplicated else n
    clearance = rt.rest["ball_l"].translation.z - rt.ground_z()
    locked = 0
    for leg in FEET:
        thigh, calf, foot, ball = leg
        heights = [poses[k]["heads"][ball].z - rt.ground_z() for k in range(n)]
        low = [h < CONTACT_HEIGHT_M for h in heights]
        # a frame is stance when it and a neighbour are low, so the clip's last frame can be held too
        stance = [k for k in range(n) if low[k] and ((k + 1 < n and low[k + 1]) or (k > 0 and low[k - 1]))]
        runs = []
        for k in stance:
            if runs and k == runs[-1][-1][0] + 1:
                runs[-1].append((k, k))
            else:
                runs.append([(k, k)])
        if loop and len(runs) > 1 and runs[0][0][0] == 0 and runs[-1][-1][0] == n - 1:
            # the stance runs on across the seam: the first run's frames come after the last run's
            runs[-1] += [(k, t + period) for k, t in runs.pop(0)]
        for run in runs:
            ground = [poses[k]["heads"][ball] + forward * (move_speed * t / fps) for k, t in run]
            mean = sum(ground, Vector()) / len(ground)
            mean.z = rt.ground_z() + clearance
            for k, t in run:
                world, heads = poses[k]["world"], poses[k]["heads"]
                # the ball is the contact the checks judge; the ankle goal keeps the foot's own rotation
                goal = mean - forward * (move_speed * t / fps) - (heads[ball] - heads[foot])
                knee_new, ankle_new = two_bone(heads[thigh], heads[calf], heads[foot], goal)
                d_thigh = min_rotation(heads[calf] - heads[thigh], knee_new - heads[thigh])
                world[thigh] = d_thigh @ world[thigh]
                old_calf_dir = d_thigh @ (heads[foot] - heads[calf])
                world[calf] = min_rotation(old_calf_dir, ankle_new - knee_new) @ d_thigh @ world[calf]
                poses[k]["heads"] = rt.heads(world, poses[k]["offset"])
                locked += 1
    return locked


def pelvis_yaw(poses):
    """Degrees the pelvis turns about the vertical from the first frame to the last."""
    turn = poses[-1]["world"]["pelvis"] @ poses[0]["world"]["pelvis"].inverted()
    v = turn @ Vector((0.0, -1.0, 0.0))
    # facing starts at -Y; the character's left is +X, so a left turn swings the facing toward +X
    return math.degrees(math.atan2(v.x, -v.y))


def source_loop_closes(rt, f0, f1, limit_deg=0.5):
    """True when every mapped source bone's pose at the last frame is within `limit_deg` of the first."""
    def pose(frame):
        bpy.context.scene.frame_set(frame)
        ev = rt.src.evaluated_get(bpy.context.evaluated_depsgraph_get())
        return {e["source"]: ev.pose.bones[e["source"]].matrix.to_quaternion()
                for e in rt.entries.values() if e["policy"] in ("map", "aim")}
    first, last = pose(f0), pose(f1)
    return all(math.degrees(first[b].rotation_difference(last[b]).angle) < limit_deg for b in first)


def main():
    a = common.args()
    common.empty_scene()
    fps = float(a.get("fps", 30))
    # the importer turns seconds into frames at the scene's rate, so the rate is set first
    bpy.context.scene.render.fps, bpy.context.scene.render.fps_base = int(fps), 1.0
    tgt, rig = common.build_target(a["rig"])
    src = common.import_glb(a["source"])
    mapping = common.load_json(a["map"])
    source_bones = [b.name for b in src.data.bones]
    refusal = validate_map(mapping, [b.name for b in tgt.data.bones], source_bones)
    feet = [mapping["feet"][k] for k in ("foot_l", "ball_l", "foot_r", "ball_r")]
    refusal = refusal or source_ground_refusal(src, feet)
    if refusal:
        print("CLIPS_REFUSED", refusal, flush=True)
        sys.exit(3)
    action = bpy.data.actions.get(a["action"])
    if action is None:
        print("CLIPS_REFUSED", f"no action {a['action']!r}; have {sorted(x.name for x in bpy.data.actions)}")
        sys.exit(3)
    src.animation_data.action = action
    if src.animation_data.action_slot is None and len(action.slots):
        src.animation_data.action_slot = action.slots[0]
    f0, f1 = (int(round(v)) for v in action.frame_range)
    rt = Retarget(tgt, src, mapping)
    root_mode = a.get("root-mode", "in_place")
    poses = []
    travel_first = travel_last = None
    for f in range(f0, f1 + 1):
        world, offset, horizontal = rt.pose_frame(f, root_mode)
        poses.append({"world": world, "offset": offset, "heads": rt.heads(world, offset)})
        travel_first = travel_first if travel_first is not None else horizontal.copy()
        travel_last = horizontal.copy()
    travel = travel_last - travel_first
    forward = Vector((0.0, -1.0, 0.0))
    move_speed = float(a["move-speed"]) if "move-speed" in a else (
        stance_speed(rt, poses, fps, forward) if root_mode == "in_place" else 0.0)
    loop = str(a.get("loop", "0")) == "1"
    closes = loop and source_loop_closes(rt, f0, f1)
    locked = (foot_lock(rt, poses, fps, move_speed, forward, loop=loop, duplicated=closes)
              if str(a.get("foot-lock", "0")) == "1" else None)
    seam_copied = False
    if closes:
        # the source's last frame repeats its first; the lock can leave them apart, so the copy is exact
        poses[-1] = {"world": dict(poses[0]["world"]), "offset": poses[0]["offset"].copy(),
                     "heads": poses[0]["heads"]}
        seam_copied = True
    frames = list(range(0, f1 - f0 + 1))
    rots = {n: [] for n in rt.order if rt.entries[n]["policy"] in ("map", "aim", "rest")}
    pelvis_locs = []
    for pose in poses:
        r, loc = rt.basis(pose["world"], pose["offset"])
        for n in rots:
            rots[n].append(r[n])
        pelvis_locs.append(loc)
    clip = bpy.data.actions.new(a["name"])
    common.key_bones(tgt, clip, frames, rots, {"pelvis": pelvis_locs})
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 0, frames[-1]
    common.export_clip(tgt, clip, a["out"], {"fps": fps, "frame_start": 0, "frame_end": frames[-1]})
    report = {"source_frames": [f0, f1], "fps": fps, "hip_ratio": rt.ratio,
              # glTF axes: Blender's -Y (the way the character faces) is +Z; yaw positive to the left
              "root_track": {"travel_m": round(travel.length, 6), "dx_m": round(travel.x, 6),
                             "dz_m": round(-travel.y, 6), "yaw_deg": round(pelvis_yaw(poses), 3)},
              "loop_seam_copied": seam_copied,
              "foot_lock": {"ran": locked is not None, "frames_locked": locked or 0, "move_speed_mps": move_speed},
              "mapped": sorted(rots)}
    if a.get("report"):
        common.write_json(a["report"], report)
    common.done()


if __name__ == "__main__":
    main()
