"""Read a source kit's rig and actions, for writing its bone map.

    blender -b --python-exit-code 1 --python inspect_source.py -- --source KIT.glb --out FINDINGS.json \
        [--fps 30]

Writes the armature object's name and transform, the scene unit scale, each bone's name, parent, rest
head and tail in metres (world space) and roll axis, the lowest rest foot candidates, the forward
direction the toes point, and every action with its frame range at the given fps.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

import common  # noqa: E402


def main():
    a = common.args()
    common.empty_scene()
    fps = float(a.get("fps", 30))
    bpy.context.scene.render.fps, bpy.context.scene.render.fps_base = int(fps), 1.0
    src = common.import_glb(a["source"])
    bones = {}
    for b in src.data.bones:
        m = src.matrix_world @ b.matrix_local
        bones[b.name] = {"parent": b.parent.name if b.parent else None,
                         "head": [round(c, 5) for c in src.matrix_world @ b.head_local],
                         "tail": [round(c, 5) for c in src.matrix_world @ b.tail_local],
                         "z_axis": [round(c, 4) for c in m.to_3x3() @ Vector((0, 0, 1))],
                         "children": [c.name for c in b.children]}
    lowest = sorted(bones, key=lambda n: bones[n]["head"][2])[:6]
    actions = []
    for act in bpy.data.actions:
        f0, f1 = act.frame_range
        actions.append({"name": act.name, "frame_start": round(f0, 3), "frame_end": round(f1, 3),
                        "seconds": round((f1 - f0) / fps, 4)})
    tallest = max(b["head"][2] for b in bones.values())
    common.write_json(a["out"], {
        "source": Path(a["source"]).name, "fps": fps,
        "armature": {"name": src.name, "location": list(src.location), "rotation": list(src.rotation_euler),
                     "scale": list(src.scale)},
        "unit_scale": bpy.context.scene.unit_settings.scale_length,
        "bone_count": len(bones), "height_m": round(tallest, 4), "lowest_heads": lowest,
        "bones": bones, "actions": sorted(actions, key=lambda x: x["name"])})
    common.done()


if __name__ == "__main__":
    main()
