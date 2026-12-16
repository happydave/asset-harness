"""WI 2901 spike: where a library clip's hands and head are, per source frame, to find a clip that starts in a guard.

    blender -b --python-exit-code 1 --python probe_clips.py -- OUT.json RIG.glb[:CLIP,CLIP...]...

For every clip (all of a rig's when none are named) it records the head's and both hands' armature-space positions at
the first, middle and last frames, and the hands' height as a share of the head's. It also writes the bone names and
parents, and every frame of the clips named.
"""
import json
import sys

import bpy

TRACK = ("Head", "hand_l", "hand_r", "pelvis", "spine_03", "foot_l", "foot_r")


def main():
    out, *specs = sys.argv[sys.argv.index("--") + 1:]
    report = {}
    for spec in specs:
        path, _, names = spec.partition(":")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=path)
        arm = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE")
        ad = arm.animation_data or arm.animation_data_create()
        for tr in list(ad.nla_tracks):
            ad.nla_tracks.remove(tr)
        track = [b.name for b in arm.pose.bones if b.name in TRACK]
        rec = {"fps": bpy.context.scene.render.fps,
               "bones": {b.name: b.parent.name if b.parent else None for b in arm.data.bones},
               "matrix_world": [list(r) for r in arm.matrix_world], "clips": {}}
        wanted = names.split(",") if names else [a.name for a in bpy.data.actions]
        for name in wanted:
            act = bpy.data.actions[name]
            for pb in arm.pose.bones:
                pb.location = (0, 0, 0); pb.rotation_quaternion = (1, 0, 0, 0); pb.scale = (1, 1, 1)
            ad.action = act
            if ad.action_slot is None and len(act.slots):
                ad.action_slot = act.slots[0]
            a, b = act.frame_range
            times = [a, (a + b) / 2, b] if not names else [a + i for i in range(int(b - a) + 1)]
            rows = []
            for t in times:
                bpy.context.scene.frame_set(int(t), subframe=t - int(t))
                bpy.context.view_layer.update()
                rows.append({"t": round(t, 2), **{n: [round(v, 3) for v in arm.matrix_world @ arm.pose.bones[n].head]
                                                  for n in track}})
            rec["clips"][name] = {"range": [a, b], "rows": rows}
        report[path] = rec
    with open(out, "w") as f:
        json.dump(report, f, indent=1)
    print("PROBE_DONE")


main()
