"""Bake a keyed table onto `Human.rig` and export it as a clip glb.

    blender -b --python-exit-code 1 --python keyed.py -- --rig RIG.json --table TABLE.json \
        --out CLIP.glb --name SET_NAME [--report REPORT.json]

A table is authored in world terms (Blender axes: +Z up, the character faces −Y, its left is +X). Each key
gives some bones an `aim` (the world direction the bone points along) or a `rotate` ([x, y, z, degrees]:
a world rotation applied to the orientation the bone inherits), and optionally a `pelvis_offset` in
metres. Bones a key leaves out keep their rest relative to their parent. Between keys each bone's
local rotation is slerped with a quintic ease in and out, one key per frame, so the export needs no sampling.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

import common  # noqa: E402


def rot3(m):
    return m.to_3x3().normalized()


def pose_at_key(obj, key):
    """Bone-local rotations for one key, parents before children, and the pelvis location."""
    bones = obj.data.bones
    order = []
    stack = [b for b in bones if b.parent is None]
    while stack:
        b = stack.pop(0)
        order.append(b)
        stack[0:0] = list(b.children)
    world, local = {}, {}
    spec = key.get("bones", {})
    for b in order:
        r_rest = rot3(b.matrix_local)
        expected = r_rest if b.parent is None else world[b.parent.name] @ rot3(b.parent.matrix_local).inverted() @ r_rest
        w = expected
        entry = spec.get(b.name)
        if entry and "aim" in entry:
            now = expected @ Vector((0, 1, 0))
            w = now.rotation_difference(Vector(entry["aim"]).normalized()).to_matrix() @ expected
        elif entry and "rotate" in entry:
            x, y, z, deg = entry["rotate"]
            w = Matrix.Rotation(math.radians(deg), 3, Vector((x, y, z)).normalized()) @ expected
        world[b.name] = w
        local[b.name] = (expected.inverted() @ w).to_quaternion()
    offset = Vector(key.get("pelvis_offset", (0.0, 0.0, 0.0)))
    loc = rot3(bones["pelvis"].matrix_local).inverted() @ offset
    return local, loc


def ease(u):
    """Quintic ease: zero velocity and acceleration at each key, so no acceleration jumps there."""
    return u * u * u * (u * (6 * u - 15) + 10)


def main():
    a = common.args()
    common.empty_scene()
    table = common.load_json(a["table"])
    fps = float(table.get("fps", 30))
    bpy.context.scene.render.fps, bpy.context.scene.render.fps_base = int(fps), 1.0
    obj, _ = common.build_target(a["rig"])
    keys = sorted(table["keys"], key=lambda k: k["frame"])
    if keys[0]["frame"] != 0 or keys[-1]["frame"] != table["frame_end"]:
        print("CLIPS_REFUSED", "a table's keys must start at frame 0 and end at frame_end", flush=True)
        sys.exit(3)
    animated = sorted({name for k in keys for name in k.get("bones", {})})
    poses = [pose_at_key(obj, k) for k in keys]
    frames = list(range(0, table["frame_end"] + 1))
    rots = {n: [] for n in animated}
    locs = []
    for f in frames:
        i = max(j for j, k in enumerate(keys) if k["frame"] <= f)
        j = min(i + 1, len(keys) - 1)
        span = keys[j]["frame"] - keys[i]["frame"]
        u = ease((f - keys[i]["frame"]) / span) if span else 0.0
        for n in animated:
            rots[n].append(poses[i][0][n].slerp(poses[j][0][n], u))
        locs.append(poses[i][1].lerp(poses[j][1], u))
    clip = bpy.data.actions.new(a["name"])
    location = {"pelvis": locs} if any(k.get("pelvis_offset") for k in keys) else {}
    common.key_bones(obj, clip, frames, rots, location)
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 0, frames[-1]
    common.export_clip(obj, clip, a["out"], {"fps": fps, "frame_start": 0, "frame_end": frames[-1]})
    if a.get("report"):
        common.write_json(a["report"], {"fps": fps, "mapped": animated, "keys": len(keys),
                                        "root_track": {"travel_m": 0.0, "dx_m": 0.0, "dz_m": 0.0, "yaw_deg": 0.0},
                                        "foot_lock": {"ran": False, "frames_locked": 0}})
    common.done()


if __name__ == "__main__":
    main()
