"""Shared Blender helpers: arguments, the target armature built from MPFB's rig file, glb import and
export with the pinned settings, and writing keys through a slotted action's channelbag."""
import json
import sys

import bpy
from bpy_extras import anim_utils
from mathutils import Matrix, Quaternion, Vector

ARMATURE = "Human.rig"
DONE = "CLIPS_DONE"


def args():
    """Arguments after `--` as a dict of `--key value` pairs."""
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out, i = {}, 0
    while i < len(argv):
        key = argv[i].lstrip("-")
        if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
            out[key] = argv[i + 1]
            i += 2
        else:
            out[key] = True
            i += 1
    return out


def load_json(path):
    with open(path) as fh:
        return json.load(fh)


def write_json(path, data):
    with open(path, "w") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)


def empty_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def bone_order(rig):
    order, seen = [], set()

    def visit(name):
        if name in seen:
            return
        if rig[name]["parent"]:
            visit(rig[name]["parent"])
        seen.add(name)
        order.append(name)

    for name in sorted(rig):
        visit(name)
    return order


def build_target(rig_path):
    """`Human.rig` with MPFB's 53 bones at their default positions, rolls and parents, at the origin."""
    rig = load_json(rig_path)
    data = bpy.data.armatures.new(ARMATURE)
    obj = bpy.data.objects.new(ARMATURE, data)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    for name in bone_order(rig):
        spec = rig[name]
        eb = data.edit_bones.new(name)
        eb.head = Vector(spec["head"]["default_position"])
        eb.tail = Vector(spec["tail"]["default_position"])
        if (eb.tail - eb.head).length < 1e-6:
            raise SystemExit(f"bone {name} has zero length in the rig file")
        eb.roll = spec["roll"]
        if spec["parent"]:
            eb.parent = data.edit_bones[spec["parent"]]
            eb.use_connect = bool(spec.get("use_connect"))
        eb.use_inherit_rotation = spec.get("use_inherit_rotation", True)
        eb.use_local_location = spec.get("use_local_location", True)
        eb.inherit_scale = spec.get("inherit_scale", "FULL")
    bpy.ops.object.mode_set(mode="OBJECT")
    for pb in obj.pose.bones:
        pb.rotation_mode = "QUATERNION"
    return obj, rig


def describe_armature(obj):
    """Bone names, parents and rest matrices in armature space."""
    out = {}
    for b in obj.data.bones:
        out[b.name] = {"parent": b.parent.name if b.parent else None,
                       "head": list(b.head_local), "tail": list(b.tail_local),
                       "matrix_local": [list(r) for r in b.matrix_local]}
    return out


def import_glb(path):
    """Import a glb with the pinned settings; the new armature object."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path), bone_heuristic="BLENDER")
    arms = [o for o in bpy.data.objects if o not in before and o.type == "ARMATURE"]
    if len(arms) != 1:
        raise SystemExit(f"{path}: expected one armature, found {len(arms)}")
    return arms[0]


def channelbag(obj, action):
    """The channelbag that animates `obj` in `action` (Blender 5.x slotted actions)."""
    if obj.animation_data is None:
        obj.animation_data_create()
    obj.animation_data.action = action
    slot = obj.animation_data.action_slot
    if slot is None:
        slot = action.slots.new(id_type="OBJECT", name=obj.name)
        obj.animation_data.action_slot = slot
    return anim_utils.action_ensure_channelbag_for_slot(action, slot)


def write_curve(bag, data_path, index, frames, values, group):
    fc = bag.fcurves.new(data_path, index=index, group_name=group)
    fc.keyframe_points.add(len(frames))
    co = [c for pair in zip(frames, values) for c in pair]
    fc.keyframe_points.foreach_set("co", co)
    fc.keyframe_points.foreach_set("interpolation", [1] * len(frames))  # LINEAR
    fc.update()
    return fc


def key_bones(obj, action, frames, rotations, locations):
    """Write `rotations` ({bone: [Quaternion per frame]}) and `locations` ({bone: [Vector]}) as the
    action's only channels: no location or scale channel on any other bone."""
    bag = channelbag(obj, action)
    for name, quats in rotations.items():
        dp = f'pose.bones["{name}"].rotation_quaternion'
        prev = None
        fixed = []
        for q in quats:
            q = Quaternion(q)
            if prev is not None and prev.dot(q) < 0:
                q.negate()
            fixed.append(q)
            prev = q
        for i in range(4):
            write_curve(bag, dp, i, frames, [q[i] for q in fixed], name)
    for name, locs in locations.items():
        dp = f'pose.bones["{name}"].location'
        for i in range(3):
            write_curve(bag, dp, i, frames, [v[i] for v in locs], name)


def export_clip(obj, action, path, extras):
    """Export `obj` with `action` as the only animation, the clip record in its `extras`."""
    for k in list(action.keys()):
        del action[k]
    for k, v in extras.items():
        if not isinstance(v, (int, float, str, bool)):
            raise ValueError(f"extras[{k!r}]: only scalars go through Blender; the set command writes the record")
        action[k] = v
    for other in list(bpy.data.actions):
        if other is not action:
            bpy.data.actions.remove(other)
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True,
                              export_animation_mode="ACTIONS", export_extras=True,
                              export_anim_slide_to_zero=True, export_force_sampling=False,
                              export_def_bones=False, export_optimize_animation_size=False)


def rest_world(obj, name):
    return obj.matrix_world @ obj.data.bones[name].matrix_local


def done():
    print(DONE, flush=True)
