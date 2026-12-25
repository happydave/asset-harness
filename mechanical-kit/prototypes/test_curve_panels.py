#!/usr/bin/env python3
"""The curve of curve_panels.py on small parts of known size, and its command on small files.

  python3 mechanical-kit/prototypes/test_curve_panels.py

Needs Blender (MK_BLENDER, default ~/blender-5.2/blender), which runs this file again with the checks.
"""
import hashlib
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import traceback
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLENDER = os.environ.get("MK_BLENDER") or str(Path.home() / "blender-5.2" / "blender")
END = "ALL CHECKS RAN"
X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
MM = 0.001


def run(script, *args, out=None):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([BLENDER, "-b", "--factory-startup", "--python-use-system-env", "--python-exit-code", "1", "--python",
                           str(HERE / script), "--", *map(str, args)], stdout=out or subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          timeout=120, env=env)


if "bpy" not in sys.modules and "--" not in sys.argv:
    done = run(Path(__file__).name, "checks")
    lines = [line for line in done.stdout.splitlines() if line.startswith(("[ok]", "[FAIL]", "RESULT"))]
    print("\n".join(lines))
    if done.returncode or END not in done.stdout:
        print("\n".join(done.stdout.splitlines()[-25:]) if not any(line.startswith("[FAIL]") for line in lines) else "", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)

import bmesh  # noqa: E402
import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402
from mathutils.bvhtree import BVHTree  # noqa: E402

sys.path.insert(0, str(HERE))
import curve_panels  # noqa: E402
from curve_panels import curve  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"[{'ok' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail != "" and not ok else ""), flush=True)


def close(a, b, by=1e-6):
    return abs(a - b) <= by


def even(u, strips):
    """The share of the height at `u` of the half-width at fullness 2, on the straight line between two slices."""
    i, t = divmod(min(abs(u), 1) * strips / 2, 1)
    low, high = (1 - min(1, 2 * j / strips) ** 2 for j in (i, i + 1))
    return low * (1 - t) + high * t


# ---- parts

def part(*pieces):
    """A mesh object of separate closed solids, each (points, faces)."""
    me = bpy.data.meshes.new("part")
    points, faces = [], []
    for p, f in pieces:
        faces += [[i + len(points) for i in q] for q in f]
        points += p
    me.from_pydata(points, [], faces)
    o = bpy.data.objects.new("part", me)
    bpy.context.scene.collection.objects.link(o)
    return o


def block(low, high):
    (a, b, c), (d, e, f) = low, high
    points = [(x, y, z) for x in (a, d) for y in (b, e) for z in (c, f)]
    return points, [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]


def window_sheet(cut_in_triangles=False):
    """1.0 by 1.2 m, 3 cm thick, facing +x, with a hole; y across and z up."""
    outer, inner = [(-0.5, 0), (0.5, 0), (0.5, 1.2), (-0.5, 1.2)], [(-0.36, 0.66), (0.36, 0.66), (0.36, 1.08), (-0.36, 1.08)]
    points = [(x, y, z) for x in (0, -0.03) for loop in (outer, inner) for y, z in loop]
    faces = []
    for i in range(4):
        j = (i + 1) % 4
        faces += [(i, j, 4 + j, 4 + i), (8 + i, 12 + i, 12 + j, 8 + j), (i, 8 + i, 8 + j, j), (4 + i, 4 + j, 12 + j, 12 + i)]
    if cut_in_triangles:
        faces = [t for f in faces for t in ((f[0], f[1], f[2]), (f[0], f[2], f[3]))]
    return points, faces


def arch(radius=0.5, thick=0.01, half=0.13, segments=10, butted=True):
    """An arch round the x axis; ten blocks end to end, as a list of solids."""
    out = []
    for i in range(segments):
        points = []
        for t in (math.radians(20 + 140 * i / segments), math.radians(20 + 140 * (i + 1) / segments)):
            points += [(x, r * math.cos(t), r * math.sin(t)) for r, x in ((radius, -half), (radius + thick, -half), (radius + thick, half), (radius, half))]
        out.append((points, [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]))
    return out


SHEET = block((-0.5, -0.25, -0.01), (0.5, 0.25, 0.01))      # 1.0 by 0.5 m, facing +z


def places(o):
    return [v.co.copy() for v in o.data.vertices]


def moved(o, at, axis=2, was=None, by=1e-5):
    """How far the vertices that stand at `at` (None for any) have moved along `axis` from `was`."""
    found = {round(p[axis] - was, 7) for p in places(o) if all(want is None or abs(p[i] - want) < by for i, want in enumerate(at))}
    return found


def top(o, x, y, thick=0.01):
    """The heights that the sheet's upper side has gained at (x, y)."""
    return sorted(round(p.z - thick, 6) for p in places(o) if abs(p.x - x) < 1e-5 and abs(p.y - y) < 1e-5)[-1:]


def groups(o):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    out = [[v.co.copy() for v in g] for g in curve_panels.solids(bm.verts)]
    bm.free()
    return out


def sound(o):
    """(every edge has two faces, volume, smallest face area)."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    got = all(len(e.link_faces) == 2 for e in bm.edges), bm.calc_volume(signed=True), min(f.calc_area() for f in bm.faces)
    bm.free()
    return got


def shot(o):
    return [tuple(v.co) for v in o.data.vertices], [tuple(p.vertices) for p in o.data.polygons]


# ---- the curve

def curve_and_hold():
    o = part(SHEET)
    got = curve(o, [X], out=Z, strips=4)
    check("C1 the middle rises by 4 % of the width", top(o, 0, 0.25) == [0.04], top(o, 0, 0.25))
    check("C1 half-way out it rises 30 mm", top(o, 0.25, 0.25) == [0.03] == top(o, -0.25, 0.25), top(o, 0.25, 0.25))
    check("C1 the edges stay", top(o, 0.5, 0.25) == [0] == top(o, -0.5, 0.25), top(o, 0.5, 0.25))
    low = sorted(p.z for p in places(o) if abs(p.x) < 1e-6)
    check("C1 both sides of a sheet move together", close(low[0], 0.03) and close(low[-1], 0.05), low)
    check("C12 height in metres", close(got.height, 0.04), got.height)
    o = part(SHEET)
    curve(o, [X], out=Z, strips=4, fullness=4)
    xs = sorted({round(p.x, 6) for p in places(o)})
    check("C8 with fullness 4 the slices close up towards the edges", all(close(a, b, 1e-5) for a, b in zip(xs, (-0.5, -0.39685, 0, 0.39685, 0.5))) and len(xs) == 5, xs)
    height = max(p.z - 0.01 for p in places(o) if abs(p.x - 0.39685) < 1e-4)
    check("C1 fullness 4 keeps the sheet full towards its edges", close(height, 0.024126, 1e-5), height)
    o = part(SHEET)
    curve(o, [X], out=Z, strips=8)
    xs = sorted({round(p.x, 6) for p in places(o)})
    check("C8 with fullness 2 the slices are even", xs == [i / 8 - 0.5 for i in range(9)], xs)
    o = part(SHEET)
    curve(o, [X], out=Z, strips=4, hold=0)
    check("C2 held at its middle", top(o, 0, 0.25) == [0] and top(o, 0.5, 0.25) == [-0.04], (top(o, 0, 0.25), top(o, 0.5, 0.25)))
    o = part(SHEET)
    curve(o, [X], out=Z, strips=4, hold=0.5)
    got = [top(o, x, 0.25)[0] for x in (0, 0.25, 0.5)]
    check("C2 held half-way out", got == [0.01, 0, -0.03], got)
    o = part(SHEET)
    curve(o, [X], out=Z, strips=4, rise=-0.04)
    check("a negative rise dents it", top(o, 0, 0.25) == [-0.04], top(o, 0, 0.25))
    o = part(SHEET)
    curve(o, [(5, 0, 0)], out=(0, 0, 3), strips=4)
    check("directions need not have length 1", top(o, 0, 0.25) == [0.04], top(o, 0, 0.25))


def two_directions():
    o = part(SHEET)
    curve(o, [X, Y], out=Z, strips=4)
    check("C3 the middle rises by 4 % of the first width", top(o, 0, 0) == [0.04], top(o, 0, 0))
    check("C3 half-way out in both", top(o, 0.25, 0.125) == [0.0225], top(o, 0.25, 0.125))
    rim = [abs(abs(p.z) - 0.01) for p in places(o) if close(abs(p.x), 0.5) or close(abs(p.y), 0.25)]
    check("C3 all four borders stay", len(rim) == 32 and max(rim) < 1e-6, (len(rim), max(rim)))


def front_only():
    slab = block((-0.5, -0.25, 0), (0.5, 0.25, 0.2))
    band = block((-0.5, -0.02, -0.006), (0.5, 0.02, 0.206))
    under = block((-0.5, 0.1, -0.05), (0.5, 0.14, 0.1))        # from behind the back to half-way through
    o = part(slab, band, under)
    curve(o, [X], out=Z, strips=4, front_only=True)
    slab, under, band = sorted(groups(o), key=lambda g: -max(p.y for p in g))
    at = lambda g: sorted({round(p.z, 6) for p in g if abs(p.x) < 1e-6})
    check("C4 the face moves and the back stays", at(slab) == [0, 0.24], at(slab))
    check("C4 half as far half-way through, not at all behind the back", at(under) == [-0.05, 0.12], at(under))
    check("C4 what stands proud of the face moves as the face does", at(band) == [-0.006, 0.246], at(band))


def around_a_line():
    r = 0.51
    bead = [([(x + 0.12, y, z) for x, y, z in ((p[0] * 0.03, p[1], p[2]) for p in piece[0])], piece[1]) for piece in arch(r, 0.006)]
    o = part(*arch(), *bead)
    curve(o, [X], around=((0.3, 0, 0), X), strips=4)
    height = 0.04 * 0.26
    big = max(groups(o), key=lambda g: len({round(p.x, 4) for p in g}) * 1000 + max(p.x for p in g) - min(p.x for p in g))
    outer = lambda g, x: [math.hypot(p.y, p.z) for p in g if abs(p.x - x) < 1e-5]
    mid, rim = sorted(outer(big, 0)), sorted(outer(big, 0.13))
    check("C5 the middle grows by the height at every angle", len(mid) == 22 and close(mid[0], 0.5 + height, 1e-6) and close(mid[10], 0.5 + height, 1e-6)
          and close(mid[11], r + height, 1e-6) and close(mid[-1], r + height, 1e-6), mid)
    check("C5 the edges stay", len(rim) == 22 and close(rim[0], 0.5) and close(rim[-1], r), rim)
    rest = next(g for g in groups(o) if min(p.x for p in g) > 0.1)
    grown = {round(math.hypot(p.y, p.z), 5) for p in rest if abs(p.x - 0.1161) < 1e-4}
    want = {round(q + height * even(0.1161 / 0.13, 4), 5) for q in (r, r + 0.006)}
    check("C7 a bead along the arch grows with it at every angle", grown == want, (grown, want))


def which_is_the_panel():
    slab = block((-0.5, -0.25, 0), (0.5, 0.25, 0.2))
    band = block((-0.506, -0.02, -0.006), (0.506, 0.02, 0.206))
    o = part(slab, band)
    got = curve(o, [X], out=Z, strips=4)
    slab = max(groups(o), key=lambda g: max(p.y for p in g))
    ends = {round(p.z, 6) for p in slab if close(abs(p.x), 0.5)}
    check("C6 a band round the panel does not widen it", ends == {0, 0.2} and close(got.height, 0.04), (ends, got.height))
    band = min(groups(o), key=lambda g: max(p.y for p in g))
    ends = {round(p.z, 6) for p in band if close(abs(p.x), 0.506)}
    check("C6 beyond the panel's edge the curve counts as at its edge", ends == {-0.006, 0.206}, ends)


def what_follows():
    bolt = block((0.34, 0.09, 0.01), (0.36, 0.11, 0.02))
    band = block((-0.5, -0.2, 0.01), (0.5, -0.18, 0.015))
    bracket = block((-0.05, -0.05, -0.2), (0.05, 0.05, -0.1))
    o = part(SHEET, bolt, band, bracket)
    got = curve(o, [X], out=Z, strips=4, panel=((0.6, 0.3, 0.05), (-0.6, -0.3, -0.05)))
    check("C12 the report counts them", (got.curved, got.carried, got.left, got.joined) == (2, 1, 1, 0), str(got))
    check("C12 triangles before and after", (got.before, got.after) == (48, 48 + 2 * 24), str(got))
    all_of = groups(o)
    small = next(g for g in all_of if len(g) == 8 and min(p.z for p in g) > 0)
    was = [Vector(p) for p in bolt[0]]
    lengths = lambda g: sorted((a - b).length for a in g for b in g)
    apart = max(abs(a - b) for a, b in zip(lengths(small), lengths(was)))
    check("C7 a bolt head keeps its shape", apart < 1e-6, apart)
    small.sort(key=lambda p: p.z)
    up = sum(small[4:], Vector()) - sum(small[:4], Vector())
    slope = 0.04 * (even(0.5, 4) - even(1, 4)) / 0.25
    check("C7 and leans as the panel does there", math.degrees(up.angle(Vector((slope, 0, 1)))) < 0.1, math.degrees(up.angle(Vector((slope, 0, 1)))))
    centre = sum(small, Vector()) / 8
    check("C12 where() gives its new middle", (centre - got.where((0.35, 0.1, 0.015))).length < 1e-6, centre)
    check("C7 it is moved with the panel at its middle", close(centre.z, 0.015 + 0.04 * even(0.7, 4)), centre.z)
    lifted = [p.z - 0.01 - 0.04 * even(p.x / 0.5, 4) for p in small[:4]]
    check("C7 its foot stays flush with the strip it stands on, or a hair in it", -5e-5 < min(lifted) and max(lifted) < 1e-6, lifted)
    long = next(g for g in all_of if max(p.y for p in g) < -0.17)
    check("C7 a band across the panel curves", any(close(p.x, 0) and close(p.z, 0.05) for p in long), len(long))
    still = next(g for g in all_of if max(p.z for p in g) < -0.05)
    exact = {tuple(Vector(p)) for p in bracket[0]}
    check("C7 a bracket outside the box keeps its exact place", {tuple(p) for p in still} == exact, still[:2])


def sound_mesh():
    o = part(window_sheet())
    curve(o, [Z], out=X, strips=6)
    closed, volume, area = sound(o)
    check("C9 the sheet with a window stays closed", closed)
    check("C9 it is not inside out", close(volume, 0.03 * (1.2 - 0.72 * 0.42), 5e-4), volume)
    check("C9 no face is without area", area > 1e-6, area)
    seen = {(round(p.y, 6), round(p.z, 6)) for p in places(o)}
    check("C9 the window's corners keep their place seen from the front", {(y, z) for y in (-0.36, 0.36) for z in (0.66, 1.08)} <= seen, sorted(seen))
    slivers = [tuple(round(n, 3) for n in p.normal) for p in o.data.polygons if 0.05 < abs(p.normal.x) < 0.95 or
               abs(p.normal.x) <= 0.05 and not (close(abs(p.center.y), 0.5) or close(abs(p.center.y), 0.36) or
                                               any(close(p.center.z, z, 1e-4) for z in (0, 0.66, 1.08, 1.2)))]
    check("C9 no triangle stands on edge in the sheet", not slivers, slivers)
    fine = part(([(x / 4 - 0.5, y / 4 - 0.25, z) for z in (-0.01, 0.01) for y in range(3) for x in range(5)],
                 [t for i in range(8) for a in [i + i // 4] for b in (a, a + 15) for t in
                  (((b, b + 6, b + 1), (b, b + 5, b + 6)) if b == a else ((b, b + 1, b + 6), (b, b + 6, b + 5)))]
                 + [t for x in range(4) for a, b in ((x, x + 1), (11 + x, 10 + x)) for t in ((a, b, b + 15), (a, b + 15, a + 15))]
                 + [t for y in range(2) for a, b in ((5 * y + 5, 5 * y), (5 * y + 4, 5 * y + 9)) for t in ((a, b, b + 15), (a, b + 15, a + 15))]))
    closed = sound(fine)[0] and close(sound(fine)[1], 0.01)
    plain = curve(part(SHEET), [X], out=Z, strips=6)
    got = curve(fine, [X], out=Z, strips=6)
    check("C10 a sheet given in triangles costs no more", closed and got.before == 56 and got.after == plain.after, (closed, got.before, got.after, plain.after))


def joining():
    row = [block((x, 0, 0), (x + 1, 0.4, 0.1)) for x in (0, 1, 2)]
    points, quads = row[1]
    row[1] = points, [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]
    bolt = block((1.45, 0.15, 0.1), (1.55, 0.25, 0.15))         # in the middle of a block's face, which is larger
    plate = block((2, 0, 0.05), (3, 0.4, 0.1))                  # let into a block, flush: the two faces look the same way
    away = [block((x, 5, 0), (x + 1, 5.4, 0.1)) for x in (0, 1)]
    o = part(*row, bolt, plate, *away)
    got = curve(o, [X], out=Z, strips=2, panel=((-1, -1, -1), (4, 1, 1)))
    sizes = sorted(round(max(p.x for p in g) - min(p.x for p in g), 2) for g in groups(o))
    check("C10 butted blocks become one; a bolt, a flush plate and what is outside do not", (got.joined, sizes) == (2, [0.1, 1, 1, 1, 3]), (got.joined, sizes))
    inner = [p for p in o.data.polygons if abs(p.normal.x) > 0.99 and close(p.center.x, 1, 0.01) and p.center.y < 1]
    check("C10 no face is left between them", not inner and sound(o)[0], (len(inner), sound(o)[0]))
    check("C10 nor a line across them where they met", got.after - 12 * 4 == 12 + 8 and got.before == 12 * 7, got.after)


def shading():
    o = part(SHEET)
    curve(o, [X], out=Z, strips=4)
    me = o.data
    normals = {}
    for p in me.polygons:
        for i in p.loop_indices:
            normals.setdefault(me.loops[i].vertex_index, []).append((p.normal.copy(), me.corner_normals[i].vector.copy()))
    v = next(v for v in me.vertices if close(v.co.x, 0.25) and v.co.z > 0.02 and v.co.y > 0)
    up = [(round(face.x, 4), n) for face, n in normals[v.index] if face.z > 0.5]
    check("C11 the strips are smooth into each other", len({x for x, _ in up}) == 2 and all((n - up[0][1]).length < 1e-4 for _, n in up), up)
    side = [n for face, n in normals[v.index] if face.y > 0.5]
    check("C11 the rim stays sharp", side and all(n.y > 0.99 for n in side), side)


def ridge(degrees):
    """A 1 m wide block facing +z whose top is a roof that turns by `degrees` at its ridge."""
    h = 0.5 * math.tan(math.radians(degrees / 2))
    side = [(-0.5, -0.1), (0.5, -0.1), (0.5, 0), (0, h), (-0.5, 0)]
    return part(([(x, y, z) for y in (-0.2, 0.2) for x, z in side], [(0, 1, 2, 3, 4), (9, 8, 7, 6, 5)] + [(i + 5, (i + 1) % 5 + 5, (i + 1) % 5, i) for i in range(5)]))


def own_edges():
    def sharp(o):
        """How far apart the shading of the two sides of the ridge is, in degrees."""
        curve(o, [X], out=Z, strips=4, rise=-0.04)
        me = o.data
        at = [(me.loops[i].vertex_index, me.corner_normals[i].vector.copy()) for p in me.polygons if p.normal.z > 0.5 for i in p.loop_indices]
        return math.degrees(max(a.angle(b) for v, a in at for w, b in at if v == w and close(me.vertices[v].co.x, 0)))

    turn = sharp(ridge(37))
    check("C11 an edge that is sharp while flat stays sharp when the curve opens it", 30 < turn < 35, turn)
    turn = sharp(ridge(33))
    check("C11 one that is soft stays soft", turn < 0.1, turn)
    marked = ridge(20)
    marked.data.shade_smooth()
    marked.data.attributes.new("sharp_edge", "BOOLEAN", "EDGE")
    for e in marked.data.edges:                                 # the ridge, and the rims of the two ends
        a, b = (marked.data.vertices[v].co for v in e.vertices)
        e.use_edge_sharp = close(a.x, 0) and close(b.x, 0) or close(a.y, b.y)
    turn = sharp(marked)
    check("C11 a mark for sharp is kept", turn > 10, turn)
    unmarked = ridge(50)
    unmarked.data.shade_smooth()
    turn = sharp(unmarked)
    check("C11 so is a soft edge of a smooth mesh", turn < 0.1, turn)
    row = [block((0, i, 0), (1, i + 1, 0.1)) for i in (0, 1)]
    row[1][0][:] = [(x, y, z - 0.2 * (y - 1)) for x, y, z in row[1][0]]
    o = part(*row)
    o.data.shade_smooth()
    o.data.attributes.new("sharp_edge", "BOOLEAN", "EDGE")
    for e in o.data.edges:
        e.use_edge_sharp = True
    curve(o, [X], out=Z, strips=2)
    soft = [e for e in o.data.edges if not e.use_edge_sharp and all(close(o.data.vertices[v].co.y, 1) for v in e.vertices)]
    check("C11 two solids that became one are soft where they met", len(soft) == 4, len(soft))


def repeats():
    def build():
        bpy.ops.wm.read_factory_settings(use_empty=True)
        o = part(window_sheet(), block((0, -0.45, 0.5), (0.02, -0.3, 0.53)))
        curve(o, [Z], out=X)
        path = Path(FOLDER) / "again.glb"
        bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB")
        return hashlib.sha256(path.read_bytes()).hexdigest()
    seen = {build() for _ in range(6)}
    check("the same part gives the same bytes", len(seen) == 1, len(seen))


# ---- settings that cannot be met

def refusals():
    line = ((0, 0, 0), X)
    cases = [
        ("neither out nor around", dict(along=[X]), "out"),
        ("both out and around", dict(along=[X], out=Z, around=line), "around"),
        ("around with front_only", dict(along=[X], around=line, front_only=True), "front_only"),
        ("along parallel to out", dict(along=[Z], out=Z), "square to out"),
        ("along 2 degrees off square to out", dict(along=[(1, 0, math.tan(math.radians(2)))], out=Z), "square to out"),
        ("two parallel alongs", dict(along=[X, X], out=Z), "square to each other"),
        ("two alongs 2 degrees off square", dict(along=[X, (math.tan(math.radians(2)), 1, 0)], out=Z), "square to each other"),
        ("no along", dict(along=[], out=Z), "one or two"),
        ("three alongs", dict(along=[X, Y, X], out=Z), "one or two"),
        ("around with two alongs", dict(along=[X, Y], around=line), "parallel to its line"),
        ("around with an along across its line", dict(along=[Y], around=line), "parallel to its line"),
        ("an along of no length", dict(along=[(0, 0, 0)], out=Z), "along must be a direction"),
        ("an out of no length", dict(along=[X], out=(0, 0, 0)), "out must be a direction"),
        ("a line of no length", dict(along=[X], around=((0, 0, 0), (0, 0, 0))), "around must be a direction"),
        ("a direction of two numbers", dict(along=[(1, 0)], out=Z), "along must be a direction"),
        ("no rise", dict(along=[X], out=Z, rise=0), "rise"),
        ("rise that is no number", dict(along=[X], out=Z, rise=math.nan), "rise"),
        ("endless rise", dict(along=[X], out=Z, rise=math.inf), "rise"),
        ("hold below 0", dict(along=[X], out=Z, hold=-0.01), "hold"),
        ("hold above 1", dict(along=[X], out=Z, hold=1.01), "hold"),
        ("hold part-way with two alongs", dict(along=[X, Y], out=Z, hold=0.5), "hold"),
        ("fullness below 2", dict(along=[X], out=Z, fullness=1.9), "fullness"),
        ("odd strips", dict(along=[X], out=Z, strips=5), "strips"),
        ("no strips", dict(along=[X], out=Z, strips=0), "strips"),
        ("half a strip", dict(along=[X], out=Z, strips=4.5), "strips"),
        ("strips that are no number", dict(along=[X], out=Z, strips="6"), "strips"),
        ("a line through a point of two numbers", dict(along=[X], around=((0, 0), X)), "around"),
        ("a box with corners of two numbers", dict(along=[X], out=Z, panel=((-1, -1), (1, 1))), "panel"),
        ("a box with one corner", dict(along=[X], out=Z, panel=((-1, -1, -1),)), "panel"),
        ("a box with nothing in it", dict(along=[X], out=Z, panel=((2, 2, 2), (3, 3, 3))), "panel"),
    ]
    for name, how, says in cases:
        o = part(SHEET)
        refused(name, o, how, says)
    flat = part(([(-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0)], [(0, 1, 2, 3)]))
    refused("front_only on a sheet of no thickness", flat, dict(along=[X], out=Z, front_only=True), "no size")
    o = part(SHEET)
    o.shape_key_add(name="Basis")
    refused("shape keys", o, dict(along=[X], out=Z), "shape keys")
    o = part(SHEET)
    o.modifiers.new("skin", "ARMATURE")
    refused("a skin", o, dict(along=[X], out=Z), "skin")
    for hold in (0, 1):
        o = part(SHEET)
        curve(o, [X, Y], out=Z, hold=hold)
        check(f"hold {hold} is taken with two alongs", len(o.data.vertices) > 8)


def refused(name, o, how, says):
    was = shot(o)
    try:
        curve(o, **how)
        said = "nothing"
    except ValueError as e:
        said = str(e)
    check(f"refuses {name}, and leaves the mesh", says in said and shot(o) == was, said)


# ---- the command

def png(rgb):
    row = b"\0" + bytes(rgb) * 8
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * 8)) + chunk(b"IEND", b"")


def read_glb(path):
    data = Path(path).read_bytes()
    size = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:20 + size]), data[28 + size:]


def column(gltf, binary, index):
    a = gltf["accessors"][index]
    view = gltf["bufferViews"][a["bufferView"]]
    wide = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
    kind = {5126: "f", 5123: "H", 5125: "I", 5121: "B"}[a["componentType"]]
    start = view.get("byteOffset", 0) + a.get("byteOffset", 0)
    flat = struct.unpack_from(f"<{a['count'] * wide}{kind}", binary, start)
    return [flat[i:i + wide] for i in range(0, len(flat), wide)]


def corners(path, node):
    """The mesh of a node as its triangles' corners: (place, normal, texture coordinate), in the mesh's own axes."""
    gltf, binary = read_glb(path)
    mesh = gltf["meshes"][next(n for n in gltf["nodes"] if n["name"] == node)["mesh"]]
    out = []
    for p in mesh["primitives"]:
        at = p["attributes"]
        table = list(zip(*(column(gltf, binary, at[k]) for k in ("POSITION", "NORMAL", "TEXCOORD_0"))))
        out += [table[i] for i, in column(gltf, binary, p["indices"])]
    return out


SHIFT = 0.4                         # the texture's step at the seam


def textured(o, folder):
    """Paints a sheet facing +x with a seam at y = 0.45: the texture coordinates are a known function of place on each side.
    Its stored normals lean up, so that they cannot be taken for those of the shape."""
    picture = folder / "paint.png"
    picture.write_bytes(png((90, 120, 60)))
    m = bpy.data.materials.new("paint")
    m.use_nodes = True
    image = m.node_tree.nodes.new("ShaderNodeTexImage")
    image.image = bpy.data.images.load(str(picture))
    m.node_tree.links.new(image.outputs[0], m.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    o.data.materials.append(m)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bmesh.ops.bisect_plane(bm, geom=[*bm.verts, *bm.edges, *bm.faces], plane_co=(0, 0.45, 0), plane_no=(0, 1, 0))
    bmesh.ops.triangulate(bm, faces=bm.faces)
    uv = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        for loop in f.loops:
            loop[uv].uv = texture(loop.vert.co, f.calc_center_median().y)
        f.smooth = True
    for e in bm.edges:
        e.smooth = e.calc_face_angle(4) < 0.5
    bm.to_mesh(o.data)
    bm.free()
    o.data.normals_split_custom_set([n.vector + Vector((0, 0, 0.3)) if n.vector.x > 0.9 else n.vector for n in o.data.corner_normals])


def texture(p, side):
    return 0.1 + 0.3 * p[1] + 0.05 * p[0] + (SHIFT if side > 0.45 else 0), 0.05 + 0.6 * p[2]


def command(folder, name, settings, source="in.glb"):
    path = folder / f"{name}.json"
    path.write_text(settings if isinstance(settings, str) else json.dumps(settings))
    out = folder / f"{name}.glb"
    with open(folder / f"{name}.log", "w") as log:
        code = run("curve_panels.py", folder / source, out, path, out=log).returncode
    return code, out, (folder / f"{name}.log").read_text()


def finished_file():
    folder = Path(FOLDER)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    o = part(window_sheet(), block((0, -0.45, 0.88), (0.02, -0.42, 0.92)))
    o.name = "door"
    textured(o, folder)
    other = part(SHEET)
    other.name, other["use"] = "other", "spare"
    other.matrix_world = Matrix.Translation((1, 2, 3)) @ Matrix.Rotation(0.5, 4, "Z")
    empty = bpy.data.objects.new("mount:side", None)
    bpy.context.scene.collection.objects.link(empty)
    bpy.ops.export_scene.gltf(filepath=str(folder / "in.glb"), export_format="GLB", export_extras=True)
    # a .glb is (x, z, -y) of Blender's axes
    how = {"mesh": "door", "along": [[0, 1, 0]], "out": [1, 0, 0], "strips": 6}
    code, out, log = command(folder, "door", how)
    check("C13 the command runs", code == 0 and out.exists(), log[-600:])
    check("C13 a bolt in the file is one solid, and is carried", "1 curved, 1 carried, 0 left alone, 0 joined" in log, [line for line in log.splitlines() if "CURVED" in line])
    place = lambda g: (g[0], -g[2], g[1])
    before, after = corners(folder / "in.glb", "door"), corners(out, "door")
    back = lambda p: 0.048 * even(2 * p[2] / 1.2 - 1, 6)
    sheet = [(place(p), n, uv) for p, n, uv in after if not 0.87 < p[1] < 0.93]          # without the bolt
    off = max(min(abs(p[0] - x - back(p)) for x in (0, -0.03)) for p, _, _ in sheet)
    check("C13 the mesh is where the curve puts it", len(sheet) > 100 and off < 2e-5, off)
    triangles = [sheet[i:i + 3] for i in range(0, len(sheet), 3)]
    area = min((Vector(b[0]) - Vector(a[0])).cross(Vector(c[0]) - Vector(a[0])).length / 2 for a, b, c in triangles)
    check("C9 no triangle in the file is without area", area > 1e-6, area)
    wrong = 0.0
    for t in triangles:
        middle = sum(p[1] for p, _, _ in t) / 3
        for p, _, (u, v) in t:
            want = texture((p[0] - back(p), p[1], p[2]), middle)
            wrong = max(wrong, abs(u - want[0]), abs(1 - v - want[1]))
    check("C13 the texture's layout is kept on both sides of the seam", wrong < 1e-4, wrong)
    face = [(p, n) for p, n, _ in sheet if n[0] > 0.9 and abs(p[2]) < 1e-5]
    lean = [math.degrees(math.atan2(-n[1], n[0])) for _, n in face]
    want = math.degrees(math.atan(4 * 0.048 / 1.2 * 5 / 6))
    check("C13 the normals lean with the curve at its foot", lean and all(abs(a - want) < 0.5 for a in lean), (lean[:4], want))
    old, new = read_glb(folder / "in.glb"), read_glb(out)
    pictures = [[b[g["bufferViews"][i["bufferView"]].get("byteOffset", 0):][:g["bufferViews"][i["bufferView"]]["byteLength"]] for i in g["images"]] for g, b in (old, new)]
    check("C13 the picture's bytes are the same", pictures[0] == pictures[1] and len(pictures[0]) == 1, [len(p) for p in pictures])
    rounded = lambda v: [round(x, 5) for x in v] if isinstance(v, list) else v
    nodes = [{n["name"]: {k: rounded(v) for k, v in n.items() if k not in ("mesh", "name")} for n in g["nodes"]} for g, _ in (old, new)]
    check("C13 the other nodes are as they were", nodes[0] == nodes[1] and nodes[0]["other"].get("extras") == {"use": "spare"} and "mount:side" in nodes[0], nodes)
    check("C13 so is the other mesh", sorted(corners(folder / "in.glb", "other")) == sorted(corners(out, "other")) if "TEXCOORD_0" in str(old[0]["meshes"][1]) else
          sorted(positions(folder / "in.glb", "other")) == sorted(positions(out, "other")))
    check("C13 and the materials' names", [m["name"] for m in old[0]["materials"]] == [m["name"] for m in new[0]["materials"]])
    in_turn = [how, {**how, "along": [[0, 0, 1]], "rise": 0.01}]
    code, out, log = command(folder, "twice", in_turn)
    check("C13 a list of settings is applied in turn", code == 0 and log.count("CURVED door") == 2, log[-400:])
    one, two = (max(p[0] for p, _, _ in corners(f, "door") if close(p[1], 0.6, 1e-4)) for f in (folder / "door.glb", out))
    check("C13 the second adds to the first", close(one, 0.048, 1e-5) and close(two, 0.058, 1e-5), (one, two))


def positions(path, node):
    gltf, binary = read_glb(path)
    mesh = gltf["meshes"][next(n for n in gltf["nodes"] if n["name"] == node)["mesh"]]
    return [table[i] for p in mesh["primitives"] for table in [column(gltf, binary, p["attributes"]["POSITION"])] for i, in column(gltf, binary, p["indices"])]


def turned_node():
    folder = Path(FOLDER)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    o = part(SHEET)
    o.name = "sheet"
    o.matrix_world = Matrix.Translation((0, 0, 2)) @ Matrix.Rotation(math.pi / 2, 4, "Y")       # its face now looks along +x
    bpy.ops.export_scene.gltf(filepath=str(folder / "turned.glb"), export_format="GLB")
    code, out, log = command(folder, "turned_out", {"along": [[0, 1, 0]], "out": [1, 0, 0], "strips": 4}, "turned.glb")
    check("C13 the command runs on a turned node", code == 0, log[-400:])
    if code == 0:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(out))
        o = next(o for o in bpy.context.scene.objects if o.type == "MESH")
        seen = [o.matrix_world @ v.co for v in o.data.vertices]
        middle = max(p.x for p in seen if abs(p.z - 2) < 1e-4)
        ends = max(p.x for p in seen if abs(p.z - 2.5) < 1e-4)
        check("C13 it curves in the file's axes", close(middle, 0.05, 1e-5) and close(ends, 0.01, 1e-5), (middle, ends))


def command_refusals():
    folder = Path(FOLDER)
    how = {"mesh": "door", "along": [[0, 1, 0]], "out": [1, 0, 0]}
    cases = [("unknown", {**how, "bend": 3}, "no such setting: bend"), ("unnamed", {k: v for k, v in how.items() if k != "mesh"}, "name one with mesh"),
             ("misnamed", {**how, "mesh": "boot"}, "no mesh boot"), ("nowhere", {**how, "panel": [[5, 5, 5], [6, 6, 6]]}, "panel"),
             ("aimless", {"mesh": "door", "out": [1, 0, 0]}, "along is missing"), ("garbled", "{", "curve_panels:")]
    for name, settings, says in cases:
        code, out, log = command(folder, "bad_" + name, settings)
        check(f"the command refuses {name} settings, writing nothing", code == 1 and says in log and not out.exists(), (code, out.exists(), log[-300:]))
    was = (folder / "in.glb").read_bytes()
    (folder / "bare.json").write_text(json.dumps(how))
    with open(folder / "bare.log", "w") as log:
        code = run("curve_panels.py", folder / "in.glb", folder / "in", folder / "bare.json", out=log).returncode
    check("the command refuses an output that is not named .glb, which Blender would name for itself",
          code == 1 and ".glb" in (folder / "bare.log").read_text() and (folder / "in.glb").read_bytes() == was, code)
    (folder / "in.glb").write_bytes(was)
    (folder / "same.json").write_text(json.dumps(how))
    with open(folder / "same.log", "w") as log:
        code = run("curve_panels.py", folder / "in.glb", folder / "in.glb", folder / "same.json", out=log).returncode
    check("the command refuses to write over its input", code == 1 and "is the input" in (folder / "same.log").read_text() and (folder / "in.glb").read_bytes() == was, code)


# ---- awkward shapes

def surface(o):
    """A ray down on the part at (x, y): the height of its top there."""
    bpy.context.view_layer.update()
    tree = BVHTree.FromPolygons([v.co for v in o.data.vertices], [tuple(p.vertices) for p in o.data.polygons])
    return lambda x, y, z=1.0: tree.ray_cast(Vector((x, y, z)), Vector((0, 0, -1)))[0].z


def two_directions_agree():
    for strips in (4, 6):
        o = part(window_sheet())
        curve(o, [Y, Z], out=X, strips=strips)
        me = o.data
        bpy.context.view_layer.update()
        tree = BVHTree.FromPolygons(places(o), [tuple(p.vertices) for p in me.polygons])
        spots = [(y, z) for y in (i / 37 - 0.487 for i in range(37)) for z in (j / 41 * 1.2 + 0.013 for j in range(41)) if not (abs(y) < 0.37 and 0.65 < z < 1.09)]
        thick = [tree.ray_cast(Vector((1, y, z)), Vector((-1, 0, 0)))[0].x - tree.ray_cast(Vector((-1, y, z)), Vector((1, 0, 0)))[0].x for y, z in spots]
        check(f"C3 at {strips} strips a sheet is as thick everywhere as it was", len(spots) > 900 and close(min(thick), 0.03, 2e-6) and close(max(thick), 0.03, 2e-6), (len(spots), min(thick), max(thick)))
        flat = max((p.normal.dot(me.vertices[v].co) - p.normal.dot(me.vertices[p.vertices[0]].co) for p in me.polygons for v in p.vertices), key=abs)
        check(f"C3 at {strips} strips each face is flat, so that a file splits both sides alike", abs(flat) < 1e-6, flat)
    bolt = block((0.22, 0.01, 0.01), (0.24, 0.02, 0.02))
    o = part(SHEET, bolt)
    curve(o, [X, Y], out=Z)
    small = sorted(min(groups(o), key=lambda g: max(p.x for p in g) - min(p.x for p in g)), key=lambda p: p.z)[:4]
    plate = part(SHEET)
    curve(plate, [X, Y], out=Z)
    top = surface(plate)
    gaps = [p.z - top(p.x, p.y) for p in small]
    check("C7 a bolt stays flush on a panel curved both ways", -1e-4 < min(gaps) and max(gaps) < 1e-5, gaps)


def joining_corners():
    a, corner, b = block((1, 0, 0), (2, 1, 0.1)), block((0, 0, 0), (1, 1, 0.1)), block((0, 1, 0), (1, 2, 0.1))
    for name, row in (("first", (corner, a, b)), ("last", (a, b, corner))):
        o = part(*row)
        got = curve(o, [X], out=Z, strips=2)
        closed, volume, _ = sound(o)
        check(f"C10 three blocks in an L with the corner {name} become one closed solid", (closed, got.joined, len(groups(o))) == (True, 2, 1) and close(volume, 0.3, 1e-5), (closed, volume, str(got)))
    o = part(*(block((x, y, 0), (x + 1, y + 1, 0.1)) for x in range(3) for y in range(3)))
    curve(o, [X], out=Z, strips=2)
    closed, volume, _ = sound(o)
    check("C10 nine blocks in a square become one, with nothing left inside", closed and close(volume, 0.9, 1e-5) and len(groups(o)) == 1, (closed, volume, len(groups(o))))


CARD = [(-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0)]


def thin_things():
    o = part((CARD, [(0, 1, 2, 3)]), (CARD, [(3, 2, 1, 0)]))
    got = curve(o, [X], out=Z, strips=4)
    ways = sorted(round(sum(p.area for p in o.data.polygons if p.normal.z * way > 0), 2) for way in (1, -1))
    check("C9 a card with two sides keeps both", (got.before, got.after, got.joined) == (4, 16, 0) and ways[0] == ways[1] >= 1, (str(got), ways))
    o = part(block((-0.5, -0.5, 0), (0.5, 0.5, 0.00005)))
    got = curve(o, [X], out=Z, strips=4)
    check("C9 a plate 0.05 mm thick stays whole", sound(o)[0] and got.joined == 0 and got.after == 36, str(got))


def file_of(name, *objects):
    path = Path(FOLDER) / f"{name}.glb"
    for o in bpy.context.scene.objects:
        o.select_set(o in objects)
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True)
    return path


def solids_in_a_file():
    how = {"along": [[1, 0, 0]], "out": [0, 1, 0], "strips": 4, "panel": [[-0.52, -0.1, -0.3], [0.52, 0.1, 0.3]]}
    neighbours = [("butted", block((0.5, -0.25, -0.01), (0.7, 0.25, 0.01))), ("edge", block((0.5, -0.25, 0.01), (0.7, 0.25, 0.03))),
                  ("corner", block((0.5, 0.25, 0.01), (0.7, 0.5, 0.03)))]
    for name, other in neighbours:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        file_of(name, part(SHEET, other))
        code, out, log = command(Path(FOLDER), f"{name}_out", how, f"{name}.glb")
        check(f"C7 in a file, a solid that touches the panel ({name}) stays its own and stays put", code == 0 and "height 40.0 mm" in log and "1 curved, 0 carried, 1 left alone, 0 joined" in log, log[-300:])
        if code == 0:
            seen = {tuple(round(c, 5) + 0.0 for c in (p[0], -p[2], p[1])) for p in positions(out, "part")}
            check(f"C7 its corners are where they were ({name})", {tuple(round(c, 5) + 0.0 for c in p) for p in other[0]} <= seen)
    how.pop("panel")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    file_of("row", part(*(block((x, 0, 0), (x + 1, 0.4, 0.1)) for x in (0, 1, 2))))
    code, out, log = command(Path(FOLDER), "row_out", how, "row.glb")
    check("C10 in a file butted solids are not joined", code == 0 and "3 curved, 0 carried, 0 left alone, 0 joined" in log, log[-300:])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    file_of("card", part((CARD, [(0, 1, 2, 3)]), (CARD, [(3, 2, 1, 0)])))
    code, out, log = command(Path(FOLDER), "card_out", how, "card.glb")
    check("C9 a card with two sides keeps both in a file", code == 0 and "triangles 4 -> 16" in log and len(positions(out, "part")) == 48, log[-300:])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    points, faces = SHEET
    ring = [1, 5, 7, 3]                                         # the top's corners, doubled, with a band of no width between
    file_of("band", part((points + [points[i] for i in ring], faces[:5] + [(8, 9, 10, 11)] + [(ring[i], ring[(i + 1) % 4], 8 + (i + 1) % 4, 8 + i) for i in range(4)])))
    code, out, log = command(Path(FOLDER), "band_out", how, "band.glb")
    check("C9 a bevel of no width in a file is dropped, and the solid is one", code == 0 and "triangles 20 -> 36, solids: 1 curved, 0 carried" in log, log[-300:])
    for turn in (45, 135, 225, 315):                            # a corner half-way along one edge of the top, and the triangle that fills the split
        bpy.ops.wm.read_factory_settings(use_empty=True)
        split = [Matrix.Rotation(math.radians(turn), 3, "Y") @ Vector(p) for p in points + [(-0.5, 0, 0.01)]]
        path = file_of("split", part((split, faces[:5] + [(*ring, 8), (1, 8, 3)])))
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(path))
        bm = curve_panels.from_file(next(o.data for o in bpy.context.scene.objects if o.type == "MESH"))
        check(f"C9 a triangle whose corners stand in one line is stitched too ({turn} degrees)", all(len(e.link_faces) == 2 for e in bm.edges), [len(e.link_faces) for e in bm.edges])
        bm.free()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    o = part(block((-0.0005, -0.00025, -0.000004), (0.0005, 0.00025, 0.000004)), block((0.00034, 0.00009, 0.000004), (0.00036, 0.00011, 0.000014)))
    o.scale = (1000, 1000, 1000)
    file_of("scaled", o)
    code, out, log = command(Path(FOLDER), "scaled_out", how, "scaled.glb")
    check("C13 a node's scale does not weld what is apart", code == 0 and "triangles 24 -> 48" in log and "1 curved, 1 carried" in log, log[-300:])


def painted(name, points, faces, paint):
    """A file of one flat sheet in the z = 0 plane whose corners carry a texture coordinate and a grey."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    o = part((points, faces))
    uv = o.data.uv_layers.new(name="UVMap")
    grey = o.data.color_attributes.new("Color", "FLOAT_COLOR", "CORNER")
    for loop in o.data.loops:
        u, v, shade = paint(*o.data.vertices[loop.vertex_index].co[:2])
        uv.data[loop.index].uv = u, v
        grey.data[loop.index].color = (shade, shade, shade, 1)
    path = Path(FOLDER) / f"{name}.glb"
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", export_vertex_color="ACTIVE")
    return path


def bent_layouts():
    """Flat triangles whose texture is not one straight layout: what is painted at a place must stay at that place."""
    tilted = [(-0.5, -0.5, 0), (0.5, -0.5, 0), (0.2, 0.5, 0), (-0.2, 0.5, 0)]
    corner = {(-0.5, -0.5): (0, 0, 0), (0.5, -0.5): (1, 0, 1), (0.2, 0.5): (1, 1, 1), (-0.2, 0.5): (0, 1, 0)}
    grid = [(x / 8 - 0.5, y / 8 - 0.5, 0) for y in range(9) for x in range(9)]
    cells = [(y * 9 + x, y * 9 + x + 1, y * 9 + x + 10, y * 9 + x + 9) for y in range(8) for x in range(8)]
    cases = [("trapezoid", tilted, [(0, 1, 2), (0, 2, 3)], lambda x, y: corner[round(x, 1), round(y, 1)]),
             ("grid", grid, [t for a, b, c, d in cells for t in ((a, b, c), (a, c, d))], lambda x, y: ((x + 0.5) ** 2, y + 0.5, x + 0.5)),
             ("shaded grid", grid, [t for a, b, c, d in cells for t in ((a, b, c), (a, c, d))], lambda x, y: (x + 0.5, y + 0.5, (x + 0.5) ** 2))]
    for name, points, faces, paint in cases:
        source = painted(name, points, faces, paint)
        code, out, log = command(Path(FOLDER), f"{name}_out", {"along": [[1, 0, 0]], "out": [0, 1, 0], "rise": 1e-6, "strips": 4}, f"{name}.glb")
        looks = []
        for path in (source, out) if code == 0 else ():
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(filepath=str(path))
            o = next(o for o in bpy.context.scene.objects if o.type == "MESH")
            me, look = o.data, []
            me.calc_loop_triangles()
            for x, y in ((i / 40 - 0.4871, j / 40 - 0.4913) for i in range(40) for j in range(40)):
                for t in me.loop_triangles:
                    a, b, c = (me.vertices[v].co for v in t.vertices)
                    d = (b.x - a.x) * (c.y - a.y) - (c.x - a.x) * (b.y - a.y)
                    if abs(d) < 1e-12:
                        continue
                    s, r = ((x - a.x) * (c.y - a.y) - (c.x - a.x) * (y - a.y)) / d, ((b.x - a.x) * (y - a.y) - (x - a.x) * (b.y - a.y)) / d
                    if s >= 0 and r >= 0 and s + r <= 1:
                        u, v, w = (me.uv_layers[0].data[i].uv for i in t.loops)
                        k, m, n = (me.color_attributes[0].data[i].color[0] for i in t.loops)
                        look.append((*(u + (v - u) * s + (w - u) * r), k + (m - k) * s + (n - k) * r))
                        break
            looks.append(look)
        same = len(looks) == 2 and len(looks[0]) == len(looks[1]) > 500
        for i, what, by in ((0, "texture", 0.002), (2, "colour", 0.005)):     # a file's colour has 255 steps
            off = max(abs(a[i] - b[i]) for a, b in zip(*looks)) if same else math.inf
            check(f"C13 the {what} stays in its place on the {name}", off < by, off)


def kept_corners():
    """What a corner in the middle of a straight or nearly straight edge carries must not go with the corner."""
    o = part(([(-0.5, -0.5, 0), (0.1, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0)], [(0, 1, 2, 3, 4)]))
    uv = o.data.uv_layers.new(name="UVMap")
    for loop in o.data.loops:
        x, y, _ = o.data.vertices[loop.vertex_index].co
        uv.data[loop.index].uv = (0.9 if close(x, 0.1) else x + 0.5, y + 0.5)
    curve(o, [X], out=Z, strips=2)
    seen = {round(o.data.uv_layers[0].data[loop.index].uv.x, 4) for loop in o.data.loops if close(o.data.vertices[loop.vertex_index].co.x, 0.1)}
    check("C13 a corner half-way along an edge keeps its own place in the texture", seen == {0.9}, seen)
    turn = math.radians(0.04)                                   # each strip from the last: too little to see, 1.6 degrees in all
    bow = [(math.sin((i - 20) * turn) / turn / 40, y, math.cos((i - 20) * turn) / turn / 40) for i in range(41) for y in (0, 0.5)]
    o = part((bow, [(2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1) for i in range(40)]))
    curve(o, [X], out=Z, strips=2, rise=1e-6)
    top = surface(o)
    off = max(abs(top(x, 0.25, 100) - (r - x * x / 2 / r)) for r in (1 / turn / 40,) for x in (i / 50 - 0.49 for i in range(50)))
    check("C10 many small turns in one direction are not taken for one plane", off < 1e-4, off)


def two_materials():
    grid = [(x / 4 - 0.5, y / 2 - 0.5, 0) for y in range(3) for x in range(5)]
    o = part((grid, [(y * 5 + x, y * 5 + x + 1, y * 5 + x + 6, y * 5 + x + 5) for y in range(2) for x in range(4)]))
    for name in ("left", "right"):
        o.data.materials.append(bpy.data.materials.new(name))
    for p in o.data.polygons:
        p.material_index = p.center.x > 0.25
    file_of("materials", o)
    code, out, log = command(Path(FOLDER), "materials_out", {"along": [[1, 0, 0]], "out": [0, 1, 0], "strips": 4}, "materials.glb")
    gltf, binary = read_glb(out) if code == 0 else ({"meshes": [{"primitives": []}]}, b"")
    spans = {}
    for p in gltf["meshes"][0]["primitives"]:
        xs = [v[0] for v in column(gltf, binary, p["attributes"]["POSITION"])]
        spans[gltf["materials"][p["material"]]["name"]] = round(min(xs), 4), round(max(xs), 4), gltf["accessors"][p["indices"]]["count"] // 3
    check("C13 a sheet of two materials keeps each on its own part", spans == {"left": (-0.5, 0.25, 6), "right": (0.25, 0.5, 2)}, (spans, log[-300:]))


def painted_corners():
    """Colours kept on the vertices, in a script: a middle one that its neighbours do not account for must stay."""
    for kind in ("FLOAT_COLOR", "BYTE_COLOR"):
        o = part(([(x / 2, y / 2, 0) for y in range(3) for x in range(3)], [(0, 1, 4, 3), (1, 2, 5, 4), (3, 4, 7, 6), (4, 5, 8, 7)]))
        paint = o.data.color_attributes.new("paint", kind, "POINT")
        for i, c in enumerate(paint.data):
            c.color = (i == 4, 0, 0, 1)
        curve(o, [X], out=Z, strips=4)
        paint = o.data.color_attributes["paint"]
        seen = {(round(v.co.x, 3), round(v.co.y, 3)): round(paint.data[v.index].color[0], 2) for v in o.data.vertices}
        check(f"C13 a colour on a vertex stays, and fades evenly from it ({kind})", len(o.data.color_attributes) == 1 and paint.data_type == kind and
              seen.get((0.5, 0.5)) == 1 and close(seen.get((0.25, 0.5), 9), 0.5, 0.011) and seen.get((0, 0.5)) == 0, seen)


CHECKS = [curve_and_hold, two_directions, front_only, around_a_line, which_is_the_panel, what_follows, sound_mesh, joining, shading, own_edges, refusals, repeats, two_directions_agree, joining_corners, thin_things, solids_in_a_file, bent_layouts, kept_corners, two_materials, painted_corners,
          finished_file, turned_node, command_refusals]
with tempfile.TemporaryDirectory(prefix="curve_panels_") as FOLDER:
    for group in CHECKS:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        try:
            group()
        except Exception:
            traceback.print_exc()
            check(f"{group.__name__} ran to its end", False, traceback.format_exc().splitlines()[-1])
print(f"RESULT {len(results)} checks, {results.count(False)} failed")
print(END, flush=True)
sys.exit(1 if False in results else 0)
