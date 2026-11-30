"""WI 2789 spike: a glb clip's bone heads and tails per frame, in Blender world space (Z up), to JSON.

  blender -b --python bake_joints.py -- --glb RIG.glb --action walk --out OUT.json
"""
import sys

import json

import bpy


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    args = dict(zip(argv[::2], argv[1::2]))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=args["--glb"])
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    names = [b.name for b in arm.data.bones]
    act = next(a for a in bpy.data.actions if a.name == args["--action"] or a.name.startswith(args["--action"]))
    arm.animation_data.action = act
    f0, f1 = (int(round(x)) for x in act.frame_range)
    scene = bpy.context.scene
    heads, tails = [], []
    for f in range(f0, f1 + 1):
        scene.frame_set(f)
        mw = arm.matrix_world
        heads.append([list(mw @ pb.head) for pb in arm.pose.bones])
        tails.append([list(mw @ pb.tail) for pb in arm.pose.bones])
    with open(args["--out"], "w") as fh:
        json.dump({"heads": heads, "tails": tails, "names": names, "fps": scene.render.fps / scene.render.fps_base,
                   "frames": [f0, f1], "action": act.name}, fh)
    print(f"{act.name}: frames {f0}-{f1}, {len(names)} bones, fps {scene.render.fps}")
    print("bones:", ", ".join(names))


main()
