"""WI 2877 spike: hit-reaction drives composed from UAL1's own clips, saved as one .blend for control_render.

    blender -b --python-exit-code 1 --python compose_hits.py -- RIG.glb OUT.blend OUT.json

Every action is keyed on whole frames 0..32. Frames 0..PRE-1 hold the guard (Punch_Jab frame 0). From frame PRE = 9
(the first frame of a Wan temporal latent) the hit plays:
- snap_<hit>: the hit clip from its frame 0 at 1.5 source frames an output frame (16 fps from 24), entered with no blend;
- x1b4_<hit>: the clip at its own speed, entered by a 4-frame cross-fade: frame PRE + j is
  slerp(guard, hit(1.5 j), min(1, (j + 1) / 4)) per bone;
- x3b4_<hit>: the same cross-fade with the clip slowed x3 (0.5 source frames an output frame);
- x3b12_<hit>: the clip slowed x3, entered by a 12-frame cross-fade (weight min(1, (j + 1) / 12)), so the guard's
  drop spans 3 latents;
- static: the guard on every frame.
Past the clip's end its last pose holds. Rotations are slerped, locations and scales lerped.
"""
import json
import sys

import bpy
from mathutils import Quaternion

FRAMES, PRE = 33, 9
BLEND = {"x1b4": 4, "x3b4": 4, "x3b12": 12}
GUARD = ("Punch_Jab", 0.0)
HITS = {"chest": "Hit_Chest", "head": "Hit_Head"}


def arm_and_clean():
    arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    if len(arms) != 1:
        raise SystemExit(f"expected one armature, found {[o.name for o in arms]}")
    arm = arms[0]
    ad = arm.animation_data or arm.animation_data_create()
    for tr in list(ad.nla_tracks):
        ad.nla_tracks.remove(tr)
    for pb in arm.pose.bones:
        if pb.rotation_mode != "QUATERNION":
            raise SystemExit(f"bone {pb.name} rotation mode {pb.rotation_mode}, expected QUATERNION")
    return arm


def use(arm, act):
    ad = arm.animation_data
    ad.action = act
    if act is not None and hasattr(ad, "action_slot") and ad.action_slot is None and len(getattr(act, "slots", [])):
        ad.action_slot = act.slots[0]


def sample(arm, name, t):
    """{bone: (location, rotation_quaternion, scale)} of action NAME at source time t (frames at 24 fps)."""
    for pb in arm.pose.bones:
        pb.location = (0, 0, 0); pb.rotation_quaternion = (1, 0, 0, 0); pb.scale = (1, 1, 1)
    use(arm, bpy.data.actions[name])
    f = int(t)
    bpy.context.scene.frame_set(f, subframe=t - f)
    return {pb.name: (pb.location.copy(), pb.rotation_quaternion.copy(), pb.scale.copy()) for pb in arm.pose.bones}


def mix(a, b, w):
    out = {}
    for k, (la, ra, sa) in a.items():
        lb, rb, sb = b[k]
        out[k] = (la.lerp(lb, w), ra.slerp(rb, w), sa.lerp(sb, w))
    return out


def plan(kind, hit, rng):
    """Per output frame: (hit source time or None, blend weight of the hit)."""
    a, b = rng
    rows = []
    for k in range(FRAMES):
        j = k - PRE
        if kind == "static" or j < 0:
            rows.append((None, 0.0))
        elif kind == "snap":
            rows.append((min(a + 1.5 * j, b), 1.0))
        else:
            step = 1.5 if kind == "x1b4" else 0.5
            rows.append((min(a + step * j, b), min(1.0, (j + 1) / BLEND[kind])))
    return rows


def main():
    rig, out_blend, out_json = sys.argv[sys.argv.index("--") + 1:][:3]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=rig)
    scene = bpy.context.scene
    if scene.render.fps / scene.render.fps_base != 24:
        raise SystemExit(f"scene fps {scene.render.fps / scene.render.fps_base}, expected 24")
    arm = arm_and_clean()
    names = [a.name for a in bpy.data.actions]
    for n in [GUARD[0], *HITS.values()]:
        if n not in names:
            raise SystemExit(f"{n} not in the rig's actions")
    q = Quaternion((1, 0, 0, 0)).slerp(Quaternion((-0.9, 0.0, 0.0, 0.43589)), 0.5)
    if abs(q.w) < 0.9:                                  # slerp must take the shorter arc
        raise SystemExit(f"slerp took the long arc: {q}")
    guard = sample(arm, *GUARD)
    ranges = {h: tuple(float(x) for x in bpy.data.actions[n].frame_range) for h, n in HITS.items()}
    specs = [("static", None)] + [(f"{kind}_{h}", h) for kind in ("snap", "x1b4", "x3b4", "x3b12") for h in HITS]
    report = {"rig": rig, "frames": FRAMES, "pre": PRE, "blend": BLEND, "guard": GUARD, "hit_ranges": ranges,
              "actions": {}}
    for name, h in specs:
        kind = name.split("_")[0]
        rows = plan(kind, HITS.get(h), ranges.get(h, (0, 0)))
        poses = []
        for t, w in rows:
            poses.append(guard if t is None else mix(guard, sample(arm, HITS[h], t), w))
        act = bpy.data.actions.new(name)
        act.use_fake_user = True                      # an action no object holds is not saved
        use(arm, None)
        arm.animation_data.action = act
        for k, pose in enumerate(poses):
            for pb in arm.pose.bones:
                loc, rot, scl = pose[pb.name]
                pb.location = loc; pb.rotation_quaternion = rot; pb.scale = scl
                for path in ("location", "rotation_quaternion", "scale"):
                    pb.keyframe_insert(path, frame=k)
        report["actions"][name] = {"hit": HITS.get(h), "rows": [[t, round(w, 3)] for t, w in rows],
                                   "frame_range": list(act.frame_range)}
        if tuple(act.frame_range) != (0.0, FRAMES - 1.0):
            raise SystemExit(f"{name}: frame range {tuple(act.frame_range)}")
        print(f"composed {name}: frames {list(act.frame_range)}")
    use(arm, None)
    bpy.ops.wm.save_as_mainfile(filepath=out_blend)
    with open(out_json, "w") as f:
        json.dump(report, f, indent=1)


main()
