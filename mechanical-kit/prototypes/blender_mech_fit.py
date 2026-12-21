#!/usr/bin/env python3
"""Measure assembled parts for check_mech_fit.py, which runs this in headless Blender:

  blender --background --python blender_mech_fit.py -- JOB.json OUT.json

Every part is placed by the mount nodes of the glbs themselves. For each pair of parts whose boxes come within NEAR of each other it gives the least
distance between them, and how far a sampled point of one lies inside a closed piece of the other. A piece that is not closed stops the run, since
it has no inside.
"""
import itertools
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

NEAR = 0.1      # metres
RAYS = [Vector(v).normalized() for v in ((0.577, 0.583, 0.571), (-0.31, 0.83, 0.47), (0.71, -0.22, -0.67))]
STEP = 2e-5     # metres past a hit before the ray goes on: well over the rounding of 32-bit positions a few metres out


class Piece:
    """One closed solid of a part: its corners, triangles and box in the assembly's frame."""

    def __init__(self, points, triangles):
        self.points, self.triangles = points, triangles
        self.tree = BVHTree.FromPolygons(points, triangles)
        self.low, self.high = ([pick(p[k] for p in points) for k in range(3)] for pick in (min, max))
        ends = np.array(points)[sorted({tuple(sorted((t[i - 1], t[i]))) for t in triangles for i in range(3)})]
        self.edges = ends[:, 0], ends[:, 1] - ends[:, 0]        # where each starts, and how it runs

    def holds(self, point):
        """Whether most of three rays from the point leave the surface through an odd number of faces: one may graze an edge."""
        if any(not l <= v <= h for l, v, h in zip(self.low, point, self.high)):
            return False
        votes = 0
        for ray in RAYS:
            crossings, at = 0, point
            while (hit := self.tree.ray_cast(at, ray)[0]) is not None:
                crossings += 1
                at = hit + ray * STEP
            votes += crossings % 2
        return votes >= 2

    def samples(self, spacing):
        """Points at most `spacing` apart over every triangle, its edges and corners included."""
        for t in self.triangles:
            a, b, c = (self.points[i] for i in t)
            n = max(1, math.ceil(max((b - a).length, (c - b).length, (a - c).length) / spacing))
            for i in range(n + 1):
                for j in range(n + 1 - i):
                    yield a + (b - a) * (i / n) + (c - a) * (j / n)


def load(path):
    """(closed pieces, as (points, triangles) in the part's own frame; {mount: matrix})."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(path))
    bpy.context.view_layer.update()
    pieces, mounts = [], {}
    for o in bpy.context.scene.objects:
        # The importer undoes the exporter's turn, which leaves the part's own frame.
        if o.type == "EMPTY" and o.name.startswith("mount:"):
            mounts[o.name[6:]] = o.matrix_world.copy()
        if o.type != "MESH":
            continue
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.transform(o.matrix_world)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        if any(len(e.link_faces) != 2 for e in bm.edges):
            sys.exit(f"cannot measure {path.name}: {o.name} has a piece that is not closed")
        bmesh.ops.triangulate(bm, faces=bm.faces)
        left = set(bm.verts)
        for start in bm.verts:
            if start not in left:
                continue
            left.discard(start)
            todo, found = [start], [start]
            while todo:
                for e in todo.pop().link_edges:
                    for v in e.verts:
                        if v in left:
                            left.discard(v)
                            todo.append(v)
                            found.append(v)
            index = {v: i for i, v in enumerate(found)}
            faces = {f for v in found for f in v.link_faces}
            pieces.append(([v.co.copy() for v in found], [tuple(index[v] for v in f.verts) for f in sorted(faces, key=lambda f: f.index)]))
        bm.free()
    return pieces, mounts


def between_edges(a, b):
    """The least distance between an edge of one piece and an edge of the other."""
    (p, d), (q, e) = a.edges, b.edges
    p, d = p[:, None], d[:, None]
    r = p - q
    dd, ee, de, dr, er = ((x * y).sum(-1) for x, y in ((d, d), (e, e), (d, e), (d, r), (e, r)))
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.nan_to_num((de * er - dr * ee) / (dd * ee - de * de), nan=0.0, posinf=0.0, neginf=0.0).clip(0, 1)     # 0 will do for parallel edges
        t = ((de * s + er) / ee).clip(0, 1)
        s = ((de * t - dr) / dd).clip(0, 1)
    return float(np.sqrt((((p + d * s[..., None]) - (q + e * t[..., None])) ** 2).sum(-1).min()))


def apart(a, b):
    """The least distance between two pieces: 0 where they cross, else from a corner of one to a face of the other, or from edge to edge."""
    if a.tree.overlap(b.tree):
        return 0.0
    return min(between_edges(a, b), *(q.tree.find_nearest(v)[3] for p, q in ((a, b), (b, a)) for v in p.points))


def gap_along_x(a, b, height, side, frame):
    """The least distance along the x of `frame`, at one height in it, from the outermost face of `a` to `b`, over z."""
    best, back = None, frame.inverted()
    out = frame.to_3x3() @ Vector((side, 0, 0))
    for k in range(-150, 151):
        outer = [(back @ h).x * side for p in a if (h := p.tree.ray_cast(frame @ Vector((side * 5, height, k * 0.01)), -out)[0]) is not None]
        if not outer:
            continue
        inner = [(back @ h).x * side for p in b if (h := p.tree.ray_cast(frame @ Vector((0, height, k * 0.01)), out)[0]) is not None]
        if inner:
            gap = min(inner) - max(outer)
            best = gap if best is None else min(best, gap)
    return best


given, out = sys.argv[sys.argv.index("--") + 1:]
job = json.loads(Path(given).read_text())
loaded, frames = {}, {}


def part(name):
    if name not in loaded:
        loaded[name] = load(Path(job["folder"]) / f"{name}.glb")
    return loaded[name]


def walk(node, matrix=Matrix(), mount=None, parent=None):
    """[(label, part, matrix, mount, parent's label)], each label with the mounts that lead to it."""
    name, children = node
    label = f"{name} at {mount}" if mount and name in ("strider_leg", "lift_upper_arm") else f"{name} of {parent.split(' at ')[-1]}" if name == "lift_forearm" else name
    yield label, name, matrix, mount, parent
    held = part(name)[1]
    for m, child in sorted(children.items()):
        if m not in held:
            sys.exit(f"cannot assemble: {name} has no mount {m}")
        yield from walk(child, matrix @ held[m], m, label)


result = {"mounts": {}, "pairs": {}}
for assembly, tree in job["assemblies"].items():
    placed = [(label, [Piece([matrix @ p for p in points], t) for points, t in part(name)[0]], mount, parent, matrix) for label, name, matrix, mount, parent in walk(tree)]
    pairs = []
    for (la, pa, ma, ua, fa), (lb, pb, mb, ub, fb) in itertools.combinations(placed, 2):
        mount = mb if ub == la else ma if ua == lb else None
        low = [max(min(p.low[k] for p in pa), min(p.low[k] for p in pb)) for k in range(3)]
        high = [min(max(p.high[k] for p in pa), max(p.high[k] for p in pb)) for k in range(3)]
        if mount is None and any(l - h > NEAR for l, h in zip(low, high)):
            continue
        gap, depth, samples = math.inf, 0.0, 0
        for a, b in itertools.product(pa, pb):
            if any(max(a.low[k], b.low[k]) - min(a.high[k], b.high[k]) > min(gap, NEAR) for k in range(3)):
                continue
            gap = min(gap, apart(a, b))
            if any(max(a.low[k], b.low[k]) > min(a.high[k], b.high[k]) for k in range(3)):
                continue
            for p, q in ((a, b), (b, a)):
                for v in p.samples(job["sample_m"]):
                    samples += 1
                    if any(not l <= x <= h for l, x, h in zip(q.low, v, q.high)):
                        continue
                    far = q.tree.find_nearest(v)[3]
                    if far > depth and q.holds(v):
                        depth = far
        wedge = {}
        if mount in job["heights"]:
            torso, arm, frame = (pa, pb, fa) if ub == la else (pb, pa, fb)
            side = 1 if mount.startswith("left") else -1
            wedge = {str(h): gap_along_x(torso, arm, h, side, frame) for h in job["heights"][mount]}
        pairs.append({"a": la, "b": lb, "mount": mount, "gap": gap if gap < math.inf else 99.0, "depth": depth, "samples": samples, "gap_at": wedge})
    result["pairs"][assembly] = pairs
    if assembly in job.get("grip", {}):
        # The pads are found in the forearm's own frame, by the x that each piece spans; placed pieces keep the order of the part's.
        names = [name for _, name, *_ in walk(tree)]
        tool, arm = placed[names.index(job["grip"][assembly])][1], placed[names.index("lift_forearm")][1]
        least, most = job["pad_x"]
        grip = {}
        for side in (1, -1):
            pads = [arm[k] for k, (points, _) in enumerate(part("lift_forearm")[0]) if all(least <= p.x * side <= most for p in points)]
            grip["+x" if side > 0 else "-x"] = {"pads": len(pads), "gap": min((apart(a, b) for a in pads for b in tool), default=99.0)}
        result.setdefault("grip", {})[assembly] = grip

for name in sorted(loaded):
    held, want, off = loaded[name][1], {m["id"]: m for m in job["mounts"].get(name, [])}, []
    for m in sorted(set(held) | set(want)):
        if m not in held or m not in want:
            off.append(f"{m}: " + ("no node" if m not in held else "not in mounts.json"))
            continue
        place, turn, _ = held[m].decompose()
        away = (place - Vector(want[m]["position_m"])).length
        between = Euler([math.radians(d) for d in want[m]["rotation_deg"]], "XYZ").to_quaternion().inverted() @ turn
        angle = math.degrees(2 * math.atan2(Vector((between.x, between.y, between.z)).length, abs(between.w)))
        if away > 1e-5 or angle > 0.001:
            off.append(f"{m}: {away * 1000:.3f} mm and {angle:.4f} degrees off")
    result["mounts"][name] = off
Path(out).write_text(json.dumps(result))
