"""Per-rig keypoint tables, posed keypoint positions and face-point visibility. NumPy only, shared by Blender and checks.

A table anchors each point on a bone's head (glTF import does not keep authored bone tails) plus an offset in rest
armature space. A point is carried by its bone's deform matrix (pose matrix in armature space times the inverse rest
matrix, so parents' motion is included) and then the armature's world matrix; its facing vector turns with the same
rotation.
"""
import json

import numpy as np

from vendor.comfy_sprite_lab.coco18 import COLOURS, LIMBS

COCO18_NAMES = ["nose", "neck", "right shoulder", "right elbow", "right wrist", "left shoulder", "left elbow",
                "left wrist", "right hip", "right knee", "right ankle", "left hip", "left knee", "left ankle",
                "right eye", "left eye", "right ear", "left ear"]


class TableError(ValueError):
    """The table is malformed or does not fit the rig. The message names the bone, index or point."""


def load_table(path_or_dict):
    t = path_or_dict if isinstance(path_or_dict, dict) else json.loads(open(path_or_dict).read())
    for key in ("rig", "format", "forward", "up", "right", "points"):
        if key not in t:
            raise TableError(f"table lacks {key!r}")
    names = [p["name"] for p in t["points"]]
    if t["format"] == "coco18":
        if len(names) != 18:
            raise TableError(f"a coco18 table holds 18 points, not {len(names)}")
        for i, (got, want) in enumerate(zip(names, COCO18_NAMES)):
            if got != want:
                raise TableError(f"coco18 point {i} must be {want!r}, not {got!r}")
        limbs = [list(l) for l in LIMBS]
        colours = [list(c) for c in COLOURS]
    elif t["format"] == "custom":
        if not t.get("limbs"):
            raise TableError("a custom table needs `limbs`")
        index = {n: i for i, n in enumerate(names)}
        limbs = []
        for a, b in t["limbs"]:
            for n in (a, b):
                if n not in index:
                    raise TableError(f"limb ({a!r}, {b!r}) names unknown point {n!r}")
            limbs.append([index[a], index[b]])
        need = max(len(limbs), len(names))
        colours = t.get("colours") or []
        if len(colours) < need:
            raise TableError(f"a custom table with {len(limbs)} limbs and {len(names)} points needs {need} colours, "
                             f"not {len(colours)}")
        colours = [list(c) for c in colours]
    else:
        raise TableError(f"unknown table format {t['format']!r}; use coco18 or custom")
    return {**t, "names": names, "limb_index": limbs, "colours_rgb": colours}


def pick_armature(names, wanted=None):
    """The armature to use among the rig's armature `names`: the one the table names in `armature`, which must be among
    them, else the only one. Several with none named, or a named one the rig lacks, is refused, naming them."""
    names = sorted(names)
    if wanted:
        if wanted in names:
            return wanted
        raise TableError(f"the table names armature {wanted!r}, which the rig lacks; its armatures: {', '.join(names) or 'none'}")
    if len(names) != 1:
        raise TableError(f"the rig has {len(names)} armatures ({', '.join(names)}); name one in the table's `armature`")
    return names[0]


def check_bones(table, bone_names):
    for i, p in enumerate(table["points"]):
        if p["bone"] not in bone_names:
            raise TableError(f"point {i} ({p['name']!r}) names bone {p['bone']!r}, which the rig lacks")


def posed_point(rest_head, offset, deform, world):
    """World position of a point: (world @ deform) applied to rest_head + offset. Matrices are 4x4."""
    p = np.append(np.asarray(rest_head, float) + np.asarray(offset, float), 1.0)
    return (np.asarray(world, float) @ np.asarray(deform, float) @ p)[:3]


def posed_facing(facing, deform, world):
    """The facing vector turned by the rotation part of world @ deform, normalised."""
    m = (np.asarray(world, float) @ np.asarray(deform, float))[:3, :3]
    u, _, vt = np.linalg.svd(m)                       # rotation part, scale removed
    v = (u @ vt) @ np.asarray(facing, float)
    return v / np.linalg.norm(v)


def face_visible(point, to_camera):
    """Facing test for a face point: dot(world facing, to_camera) > min_dot. Points without facing pass."""
    if point.get("facing") is None:
        return True, None
    d = float(np.dot(point["world_facing"], to_camera))
    return d > point.get("min_dot", 0.0), d
