#!/usr/bin/env python3
"""Measure glbs for check_parts.py, which runs this in headless Blender:

  blender --background --python blender_measure_parts.py -- OUT.json A.glb B.glb ...

OUT.json holds, per file, its bounds in metres, with the importer's turn undoing the exporter's (+Y up, +Z
forward), and its number of groups. A piece is a set of faces joined by shared corners. Two pieces are in one
group when their surfaces cross, one is inside the other, or a corner of one is within JOINED of the other's surface.
Only a closed piece has an inside.
"""
import json
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

JOINED = 1e-4   # metres


def pieces(obj):
    """[(corners in world space, tree of the faces, whether the surface is closed)] of a mesh object."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.transform(obj.matrix_world)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)     # the file splits corners along hard edges
    found, seen = [], set()
    for start in bm.verts:
        if start in seen:
            continue
        seen.add(start)
        todo, corners = [start], []
        while todo:
            v = todo.pop()
            corners.append(v)
            for e in v.link_edges:
                other = e.other_vert(v)
                if other not in seen:
                    seen.add(other)
                    todo.append(other)
        index = {v: i for i, v in enumerate(corners)}
        faces = {f for v in corners for f in v.link_faces}
        points = [v.co.copy() for v in corners]
        tree = BVHTree.FromPolygons(points, [[index[v] for v in f.verts] for f in faces])
        found.append((points, tree, all(len(e.link_faces) == 2 for f in faces for e in f.edges)))
    bm.free()
    return found


def inside(point, tree):
    """Whether a ray from the point leaves the closed surface through an odd number of faces."""
    crossings, direction = 0, Vector((0.5773, 0.5774, 0.5775))
    while (hit := tree.ray_cast(point, direction)[0]) is not None:
        crossings += 1
        point = hit + direction * 1e-5
    return crossings % 2 == 1


def joined(a, b):
    (pa, ta, closed_a), (pb, tb, closed_b) = a, b
    return bool(ta.overlap(tb) or closed_b and inside(pa[0], tb) or closed_a and inside(pb[0], ta)
                or min(tb.find_nearest(p)[3] for p in pa) <= JOINED
                or min(ta.find_nearest(p)[3] for p in pb) <= JOINED)


def groups(found):
    left, count = list(found), 0
    while left:
        count += 1
        todo = [left.pop()]
        while todo:
            piece = todo.pop()
            near = [p for p in left if joined(piece, p)]
            left = [p for p in left if not any(p is n for n in near)]
            todo += near
    return count


def measure(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    found = [p for o in bpy.context.scene.objects if o.type == 'MESH' for p in pieces(o)]
    if not found:
        raise ValueError("no geometry")
    points = [p for corners, _, _ in found for p in corners]
    return {"bounds": {name: [pick(p[k] for p in points) for k in range(3)]
                       for name, pick in (("min", min), ("max", max))},
            "groups": groups(found)}


out, *files = sys.argv[sys.argv.index("--") + 1:]
result = {}
for name in files:
    try:
        result[name] = measure(name)
    except Exception as e:
        sys.exit(f"{e}\ncannot measure {name}")     # the name last: check_parts.py shows the end of this output
Path(out).write_text(json.dumps(result))
