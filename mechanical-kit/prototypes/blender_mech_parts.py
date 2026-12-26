#!/usr/bin/env python3
"""Parametric labour-frame parts for Dust and Steel, in headless Blender 5.2:

  blender --background --python-exit-code 1 --python blender_mech_parts.py -- --out DIR --mounts ../parts-mech/mounts.json [--only a,b]

Writes one glb a part and the set's manifest. The frame, the root's name and the mounts are those of `blender_parts.py`: metres,
+Y up, +Z forward, +X the frame's left, the origin at the part's mount point. Sizes come from the game's `content/core.json`.

A part has one mesh for each surface, named `<part>_<surface>`, whose material carries the surface's name and the colour the game gives
it. There are no textures and no UVs. Every shape is a list of vertices written here, so a rebuild gives the same file.
"""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blender_parts as kit

SIDES = (-1, 1)
CUT_STEP = 0.001    # metres between the cut planes of two surfaces, and from the first to the extent's face
CUT_NEAR = 2e-5     # metres from a cut plane within which a vertex is refused: the content check welds corners at 1e-5
# Colour, metalness and roughness of Dust and Steel's style materials (`content/style/anchor.json`), and of the paint on the player's
# frame (`src/view/appearance.ts`). The game sets its own by the material's name; these are for any other viewer.
SURFACES = {
    "steel": ("#7c8186", 0.35, 0.7),
    "alloy": ("#9a9b98", 0.45, 0.55),
    "polymer": ("#3e3c39", 0.0, 0.85),
    "copper": ("#93664a", 0.5, 0.5),
    "ceramic": ("#c9c1b2", 0.0, 0.7),
    "electronics": ("#3a473d", 0.1, 0.6),
    "cell-chemistry": ("#5a5d4a", 0.15, 0.75),
    "paint": ("#b39a4a", 0.1, 0.75),
}


def linear(colour):
    """The linear factors of an sRGB colour, to six places."""
    srgb = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [round(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4, 6) for v in srgb]


# ---- shapes -----------------------------------------------------------------
class Part:
    """Collects closed pieces by surface. A vertex holds its own normal, so a rounded edge costs no more vertices than a sharp one."""

    def __init__(self):
        self.surfaces = {}

    def add(self, surface, points, normals, faces):
        held = self.surfaces.setdefault(surface, ([], [], []))
        base = len(held[0])
        held[0].extend(tuple(p) for p in points)
        held[1].extend(tuple(n) for n in normals)
        held[2].extend([base + i for i in f] for f in faces)

    def solid(self, surface, corners, faces, round_m=0.02):
        """A closed solid with flat faces. Each face is drawn in by `round_m` and keeps its own direction; the strips between faces
        blend from one to the next."""
        corners = [Vector(c) for c in corners]
        if sum(corners[f[0]].dot(corners[a].cross(corners[b])) for f in faces for a, b in zip(f[1:], f[2:])) < 0:
            faces = [f[::-1] for f in faces]
        points, normals, loops, at = [], [], [], {}
        for k, f in enumerate(faces):
            normal = sum((corners[a].cross(corners[b]) for a, b in zip(f, f[1:] + f[:1])), Vector()).normalized()
            loop = []
            for i, c in enumerate(f):
                here = corners[c]
                ahead = normal.cross((corners[f[(i + 1) % len(f)]] - here).normalized())
                behind = normal.cross((here - corners[f[i - 1]]).normalized())
                at[k, c] = len(points)
                loop.append(len(points))
                points.append(here + (ahead + behind) * (round_m / (1 + ahead.dot(behind))))
                normals.append(normal)
            loops.append(loop)
        if round_m:
            owner = {(a, b): k for k, f in enumerate(faces) for a, b in zip(f, f[1:] + f[:1])}
            follow = {}
            for (a, b), k in owner.items():
                other = owner[b, a]
                follow.setdefault(a, {})[other] = k
                if a < b:
                    loops.append([at[k, b], at[k, a], at[other, a], at[other, b]])
            for c, turn in sorted(follow.items()):
                first = k = min(turn)
                loop = []
                while not loop or k != first:
                    loop.append(at[k, c])
                    k = turn[k]
                loops.append(loop)
        self.add(surface, points, normals, loops)

    def loft(self, surface, start, end, round_m=0.02):
        """A solid between two outlines with as many corners each."""
        n = len(start)
        self.solid(surface, [*start, *end],
                   [list(range(n)), list(range(2 * n - 1, n - 1, -1)), *([i, i + n, (i + 1) % n + n, (i + 1) % n] for i in range(n))], round_m)

    def box(self, surface, low, high, round_m=0.02):
        (x0, y0, z0), (x1, y1, z1) = low, high
        self.loft(surface, [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], round_m)

    def prism(self, surface, axis, outline, low, high, round_m=0.02):
        """An outline in the two other axes, in the order x, y, z, carried along `axis`."""
        place = {"x": lambda t, a, b: (t, a, b), "y": lambda t, a, b: (a, t, b), "z": lambda t, a, b: (a, b, t)}[axis]
        self.loft(surface, *([place(t, a, b) for a, b in outline] for t in (low, high)), round_m)

    def bar(self, surface, start, end, size, end_size=None, round_m=0.02):
        """A square bar between two points in a plane of constant x. Sizes are (across x, deep)."""
        start, end = Vector(start), Vector(end)
        deep = (end - start).normalized().cross(Vector((1, 0, 0)))
        self.loft(surface, *([at + Vector((a * w / 2, 0, 0)) + deep * (b * d / 2) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
                             for at, (w, d) in ((start, size), (end, end_size or size))), round_m)

    def lathe(self, surface, origin, direction, profile, sides=16, round_m=0.012, ring=False, smooth_deg=35):
        """A profile of (along, radius) turned round an axis. It starts and ends on the axis, or is a closed loop for a `ring`.
        Corners over `smooth_deg` are rounded by `round_m`; gentler ones are smooth."""
        axis = Vector(direction).normalized()
        u = Vector((1, 0, 0)) if abs(axis.x) < 0.9 else Vector((0, 1, 0))
        u = (u - axis * u.dot(axis)).normalized()
        v = axis.cross(u)
        count = len(profile)
        legs = [(Vector(profile[(i + 1) % count]) - Vector(profile[i])) for i in range(count if ring else count - 1)]
        out = [Vector((-leg.y, leg.x)).normalized() for leg in legs]
        rings = []
        for i, at in enumerate(profile):
            at = Vector(at)
            if not ring and i in (0, count - 1):
                rings.append((at, out[min(i, count - 2)]))
            elif out[i - 1].dot(out[i]) > math.cos(math.radians(smooth_deg)):
                rings.append((at, (out[i - 1] + out[i]).normalized()))
            else:
                for leg, sign, normal in ((legs[i - 1], -1, out[i - 1]), (legs[i], 1, out[i])):
                    rings.append((at + leg.normalized() * sign * min(round_m, leg.length * 0.4), normal))
        turns = [u * math.cos(2 * math.pi * k / sides) + v * math.sin(2 * math.pi * k / sides) for k in range(sides)]
        points, normals, faces, rows, tips = [], [], [], [], []
        for at, normal in rings:
            if at.y < 1e-9:
                flat = legs[0 if not rows else -1].x == 0
                rows.append(None if flat else len(points))
                tips += [] if flat else [len(points)]
                points += [] if flat else [Vector(origin) + axis * at.x]
                normals += [] if flat else [axis * math.copysign(1, normal.x)]
                continue
            rows.append(len(points))
            points += [Vector(origin) + axis * at.x + t * at.y for t in turns]
            normals += [(axis * normal.x + t * normal.y).normalized() for t in turns]
        for a, b in zip(rows, rows[1:] + (rows[:1] if ring else [])):
            if a is None:
                faces.append([b + k for k in reversed(range(sides))])
            elif b is None:
                faces.append([a + k for k in range(sides)])
            elif a in tips:
                faces += [[a, b + (k + 1) % sides, b + k] for k in range(sides)]
            elif b in tips:
                faces += [[a + k, a + (k + 1) % sides, b] for k in range(sides)]
            else:
                faces += [[a + k, a + (k + 1) % sides, b + (k + 1) % sides, b + k] for k in range(sides)]
        self.add(surface, points, normals, faces)

    def rod(self, surface, start, end, radius, end_radius=None, sides=12, round_m=0.012):
        start, end = Vector(start), Vector(end)
        length = (end - start).length
        self.lathe(surface, start, end - start, [(0, 0), (0, radius), (length, radius if end_radius is None else end_radius), (length, 0)], sides, round_m)

    def bolts(self, surface, places, direction, radius=0.035, height=0.02):
        for at in places:
            self.rod(surface, at, Vector(at) + Vector(direction) * height, radius, sides=6, round_m=height * 0.3)

    def hose(self, surface, points, radius, sides=6):
        """A round hose through points, bent at each inner one."""
        points = [Vector(p) for p in points]
        path = [points[0]]
        for a, b, c in zip(points, points[1:], points[2:]):
            reach = min((a - b).length, (c - b).length) * 0.45
            start, end = b + (a - b).normalized() * reach, b + (c - b).normalized() * reach
            path += [start * (1 - t) ** 2 + b * 2 * t * (1 - t) + end * t ** 2 for t in (0, 1 / 3, 2 / 3, 1)]
        path.append(points[-1])
        runs = [(b - a).normalized() for a, b in zip(path, path[1:])]
        across = runs[0].orthogonal().normalized()
        out_points, normals, faces = [], [], []
        for i, at in enumerate(path):
            along = (runs[max(i - 1, 0)] + runs[min(i, len(runs) - 1)]).normalized()
            across = (across - along * across.dot(along)).normalized()
            turns = [across * math.cos(2 * math.pi * k / sides) + along.cross(across) * math.sin(2 * math.pi * k / sides) for k in range(sides)]
            out_points += [at + t * radius for t in turns]
            normals += turns
            if i:
                a, b = (i - 1) * sides, i * sides
                faces += [[a + k, a + (k + 1) % sides, b + (k + 1) % sides, b + k] for k in range(sides)]
        for first, along, order in ((0, -runs[0], reversed(range(sides))), ((len(path) - 1) * sides, runs[-1], range(sides))):
            faces.append([len(out_points) + k for k in order])
            out_points += out_points[first:first + sides]
            normals += [along] * sides
        self.add(surface, out_points, normals, faces)

    # ---- cutting ----------------------------------------------------------------
    def pieces(self, surface):
        """The faces of one surface, as lists of face numbers, a piece to a list: faces that share an edge, by position, are one piece."""
        points, _, faces = self.surfaces[surface]
        key = [tuple(round(v, 9) for v in p) for p in points]
        parent, owner = list(range(len(faces))), {}

        def find(k):
            while parent[k] != k:
                parent[k] = parent[parent[k]]
                k = parent[k]
            return k
        for k, f in enumerate(faces):
            for a, b in zip(f, f[1:] + f[:1]):
                edge = min(key[a], key[b]), max(key[a], key[b])
                if edge in owner:
                    parent[find(k)] = find(owner[edge])
                else:
                    owner[edge] = k
        groups = {}
        for k in range(len(faces)):
            groups.setdefault(find(k), []).append(k)
        return list(groups.values())

    def keep(self, surface, points, normals, faces):
        """Stores a surface with only the vertices its faces use, in their order, or drops it when no face is left."""
        used = sorted({i for f in faces for i in f})
        if not used:
            del self.surfaces[surface]
            return
        new = {i: k for k, i in enumerate(used)}
        self.surfaces[surface] = ([points[i] for i in used], [normals[i] for i in used], [[new[i] for i in f] for f in faces])

    def drop(self, low, high):
        """Leaves out every piece whose vertices all lie inside the box from `low` to `high`."""
        for surface in sorted(self.surfaces):
            points, normals, faces = self.surfaces[surface]
            gone = {k for piece in self.pieces(surface)
                    if all(all(l <= points[i][a] <= h for a, (l, h) in enumerate(zip(low, high))) for k in piece for i in faces[k])
                    for k in piece}
            if gone:
                self.keep(surface, points, normals, [f for k, f in enumerate(faces) if k not in gone])

    def cut(self, normal, face, slabs=True):
        """Keeps what lies on the side of the plane normal . p = face that `normal` points to, and closes each cut piece with a cap of
        its own surface. Each surface, in sorted order, is cut CUT_STEP further in than the one before, so that no two surfaces' caps lie
        flush. With `slabs`, an alloy rim and a polymer core reach from each cap out to the plane, as the game draws a cut.
        Raises where a vertex lies within CUT_NEAR of a cut, where a cut piece is left open or its section branches, or where a piece's
        section crosses itself or holds one loop inside another."""
        n = Vector(normal).normalized()
        caps = []
        for k, surface in enumerate(sorted(self.surfaces)):
            depth = (k + 1) * CUT_STEP
            caps += [(depth, loop) for loop in self.cut_surface(surface, n, face + depth)]
        if slabs:
            for depth, loop in caps:
                self.slab(loop, n, depth)

    def cut_surface(self, surface, n, at):
        """Cuts one surface at the plane n . p = at; returns the caps' outlines, each a list of points running round -n."""
        points, normals, faces = self.surfaces[surface]
        side = [n.dot(Vector(p)) - at for p in points]
        near = [p for p, d in zip(points, side) if abs(d) < CUT_NEAR]
        if near:
            raise ValueError(f"{surface}: a vertex at {tuple(round(v, 6) for v in near[0])} lies within {CUT_NEAR} m of a cut")
        key = [tuple(round(v, 9) for v in p) for p in points]
        points, normals = list(points), list(normals)
        made = {}

        def crossing(i, j):
            """The vertex where the edge from i to j meets the plane, worked out from its lower end so that both faces agree."""
            edge = min(i, j), max(i, j)
            if edge not in made:
                a, b = sorted(edge, key=lambda v: (key[v], v))
                t = side[a] / (side[a] - side[b])
                made[edge] = len(points)
                points.append(tuple(Vector(points[a]).lerp(Vector(points[b]), t)))
                normals.append(tuple(Vector(normals[a]).lerp(Vector(normals[b]), t).normalized()))
            return made[edge]

        def edge_key(i, j):
            return min(key[i], key[j]), max(key[i], key[j])

        kept, loops = [], []
        for piece in self.pieces(surface):
            ahead = {}
            for k in piece:
                face_ = faces[k]
                ds = [side[i] for i in face_]
                if min(ds) > 0:
                    kept.append(face_)
                    continue
                if max(ds) < 0:
                    continue
                corners = [Vector(points[i]) for i in face_]
                if len({key[i] for i in face_}) < 3:
                    continue        # a face without area, such as the strip at a sharp corner of a lathe that is not rounded
                flat = plane_of(corners)
                polygons = [face_] if convex([flat(c) for c in corners]) else [[face_[i] for i in t] for t in ear_clip([flat(c) for c in corners])]
                for polygon in polygons:
                    # A face that is not convex is cut as triangles, of which some may lie on one side only.
                    if min(side[i] for i in polygon) > 0:
                        kept.append(polygon)
                        continue
                    if max(side[i] for i in polygon) < 0:
                        continue
                    out, enter, leave = [], None, None
                    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
                        if side[a] > 0:
                            out.append(a)
                        if (side[a] > 0) != (side[b] > 0):
                            out.append(crossing(a, b))
                            if side[a] > 0:
                                leave = edge_key(a, b), out[-1]
                            else:
                                enter = edge_key(a, b), out[-1]
                    kept.append(out)
                    if enter[0] in ahead:
                        raise ValueError(f"{surface}: a cut piece's section branches at {tuple(round(v, 4) for v in points[enter[1]])}")
                    ahead[enter[0]] = leave[0], enter[1]
            found = []
            while ahead:
                start = k = min(ahead)
                loop = []
                while k in ahead:
                    k, at_ = ahead.pop(k)
                    loop.append(Vector(points[at_]))
                if k != start:
                    raise ValueError(f"{surface}: a cut leaves a piece open near {tuple(round(v, 4) for v in loop[-1])}")
                found.append(loop)
            flat = plane_of([], -n)
            for loop in found:
                outline = [flat(p) for p in loop]
                # Within a closed piece, a loop inside another runs the other way round: a hole's edge has no area of its own.
                if area(outline) <= 0:
                    raise ValueError(f"{surface}: a section with one loop inside another near {tuple(round(v, 4) for v in loop[0])}")
                if crosses(outline):
                    raise ValueError(f"{surface}: a section that crosses itself near {tuple(round(v, 4) for v in loop[0])}")
            for loop in found:
                base = len(points)
                points += [tuple(p) for p in loop]
                normals += [tuple(-n)] * len(loop)
                kept += [[base + i for i in t] for t in ear_clip([flat(p) for p in loop])]
            loops += found
        self.keep(surface, points, normals, kept)
        return loops

    def slab(self, loop, n, depth):
        """The cut face over one cap at `depth` inside the plane: an alloy slab from 0.05 mm beyond the cap to 0.5 mm short of the plane,
        and a polymer slab, drawn in towards the outline's centre, from 0.5 mm beyond the cap to the plane. The 0.05 mm is more than the
        0.01 mm at which the content check welds corners, and less than the 0.1 mm at which check_parts.py joins pieces."""
        out = -n
        outline = []
        for p in loop:
            if not outline or (p - outline[-1]).length > 2e-3:
                outline.append(p)
        while len(outline) > 1 and (outline[-1] - outline[0]).length <= 2e-3:
            outline.pop()
        outline = [p for i, p in enumerate(outline) if (p - outline[i - 1]).normalized().cross((outline[(i + 1) % len(outline)] - p).normalized()).length > 0.02]
        if len(outline) < 3:
            return
        self.loft("alloy", [p + out * 5e-5 for p in outline], [p + out * (depth - 5e-4) for p in outline], 0)
        centre = sum(outline, Vector()) / len(outline)
        if all((a - centre).cross(b - centre).dot(out) > 0 for a, b in zip(outline, outline[1:] + outline[:1])):
            inner = [centre + (p - centre) * 0.85 for p in outline]
            self.loft("polymer", [p + out * 5e-4 for p in inner], [p + out * depth for p in inner], 0)


def arc(centre, radius, first, last, count):
    """Points of an arc, in degrees, as (a, b) round `centre`."""
    return [(centre[0] + radius * math.cos(math.radians(first + (last - first) * i / (count - 1))),
             centre[1] + radius * math.sin(math.radians(first + (last - first) * i / (count - 1)))) for i in range(count)]


def hull(points):
    """The convex outline round points of a plane."""
    points = sorted(set((round(a, 6), round(b, 6)) for a, b in points))
    half = []
    for run in (points, points[::-1]):
        side = []
        for p in run:
            while len(side) > 1 and ((side[-1][0] - side[-2][0]) * (p[1] - side[-2][1]) - (side[-1][1] - side[-2][1]) * (p[0] - side[-2][0])) <= 1e-9:
                side.pop()
            side.append(p)
        half += side[:-1]
    return half


def plane_of(corners, normal=None):
    """A map from points of a plane to (a, b) in it, turned so that an outline running round `normal`, or round the normal of
    `corners` by their order, runs counter-clockwise."""
    if normal is None:
        normal = sum((a.cross(b) for a, b in zip(corners, corners[1:] + corners[:1])), Vector())
    w = Vector(normal).normalized()
    u = Vector((1, 0, 0)) if abs(w.x) < 0.9 else Vector((0, 1, 0))
    u = (u - w * u.dot(w)).normalized()
    v = w.cross(u)
    return lambda p: (p.dot(u), p.dot(v))


def turn(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def area(outline):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, outline[1:] + outline[:1])) / 2


def convex(outline):
    return all(turn(a, b, c) >= -1e-12 for a, b, c in zip(outline[-1:] + outline[:-1], outline, outline[1:] + outline[:1]))


def meet(a, b, c, d, small=1e-15):
    """Whether the edges a-b and c-d touch, those in one line included."""
    t1, t2, t3, t4 = turn(a, b, c), turn(a, b, d), turn(c, d, a), turn(c, d, b)
    if ((t1 > small and t2 < -small) or (t1 < -small and t2 > small)) and ((t3 > small and t4 < -small) or (t3 < -small and t4 > small)):
        return True
    on = lambda p, q, r: min(p[0], q[0]) - 1e-12 <= r[0] <= max(p[0], q[0]) + 1e-12 and min(p[1], q[1]) - 1e-12 <= r[1] <= max(p[1], q[1]) + 1e-12
    return ((abs(t1) <= small and on(a, b, c)) or (abs(t2) <= small and on(a, b, d))
            or (abs(t3) <= small and on(c, d, a)) or (abs(t4) <= small and on(c, d, b)))


def crosses(outline):
    """Whether two edges of an outline that do not share a corner meet."""
    edges = list(zip(outline, outline[1:] + outline[:1]))
    return any(meet(a, b, c, d) for i, (a, b) in enumerate(edges) for c, d in edges[i + 2:len(edges) - (i == 0)])


def ear_clip(outline):
    """Triangles, as triples of indices, that fill a simple outline running counter-clockwise. An ear is cut off only where its
    corner turns left and no other corner lies inside it or on it, so that no triangle is without area and no corner is left on an edge.
    Raises when no ear can be cut, as for an outline that crosses itself."""
    left = list(range(len(outline)))
    triangles = []

    def holds(q, a, b, c):
        return turn(a, b, q) >= -1e-14 and turn(b, c, q) >= -1e-14 and turn(c, a, q) >= -1e-14

    while len(left) > 3:
        for k in range(len(left)):
            a, b, c = left[k - 1], left[k], left[(k + 1) % len(left)]
            if turn(outline[a], outline[b], outline[c]) <= 1e-12:
                continue
            if any(holds(outline[q], outline[a], outline[b], outline[c]) for q in left if q not in (a, b, c)):
                continue
            triangles.append((a, b, c))
            left.pop(k)
            break
        else:
            raise ValueError(f"an outline of {len(outline)} corners that cannot be laid flat")
    if turn(*(outline[i] for i in left)) <= 1e-12:
        raise ValueError(f"an outline of {len(outline)} corners that cannot be laid flat")
    triangles.append(tuple(left))
    return triangles


# ---- parts ------------------------------------------------------------------
HIP_Y = 2.75        # the axle over the ground
KNEE, ANKLE = (-1.10, -0.72), (-2.35, 0.05)         # y and z from the hip joint
ELBOW = (-1.08, -0.1)                               # y and z from the shoulder


def strider_hips(p):
    # The pelvis stays inside x 0.76, so that the thighs swing past it.
    p.prism("steel", "x", [(2.5, -0.4), (2.5, 0.4), (2.64, 0.6), (2.92, 0.64), (3.06, 0.5), (3.06, -0.5), (2.92, -0.64), (2.64, -0.6)], -0.74, 0.74, 0.03)
    p.prism("paint", "z", [(-0.4, 2.56), (0.4, 2.56), (0.56, 2.68), (0.56, 2.9), (0.46, 3.0), (-0.46, 3.0), (-0.56, 2.9), (-0.56, 2.68)], 0.6, 0.76, 0.03)
    for x in (-0.2, 0.2):
        p.box("steel", (x - 0.04, 2.6, 0.74), (x + 0.04, 2.96, 0.8), 0.015)
    p.bolts("alloy", [(s * 0.46, y, 0.755) for s in SIDES for y in (2.72, 2.88)], (0, 0, 1))
    # The ring that the torso turns on.
    p.lathe("steel", (0, 3.0, 0), (0, 1, 0), [(0, 0), (0, 0.66), (0.1, 0.62), (0.1, 0)], 24)
    p.lathe("alloy", (0, 3.1, 0), (0, 1, 0), [(0, 0), (0, 0.78), (0.11, 0.78), (0.11, 0)], 24, 0.02)
    p.lathe("polymer", (0, 3.2, 0), (0, 1, 0), [(0, 0), (0, 0.72), (0.06, 0.72), (0.06, 0)], 24, 0.005)
    p.lathe("alloy", (0, 3.25, 0), (0, 1, 0), [(0, 0), (0, 0.76), (0.15, 0.76), (0.15, 0)], 24, 0.02)
    p.bolts("steel", [(0.7 * math.cos(math.radians(a)), 3.205, 0.7 * math.sin(math.radians(a))) for a in range(15, 360, 30)], (0, 1, 0), 0.03, 0.018)
    for s in SIDES:
        p.lathe("steel", (s * 0.7, HIP_Y, 0), (s, 0, 0), [(0, 0), (0, 0.25), (0.08, 0.25), (0.08, 0)], 16, 0.01)
        p.lathe("alloy", (s * 0.76, HIP_Y, 0), (s, 0, 0), [(0, 0), (0, 0.2), (0.14, 0.2), (0.14, 0.16), (0.24, 0.16), (0.24, 0)], 16, 0.012)
        # Gussets from the pelvis up to the ring.
        for z in (-0.34, 0.34):
            p.prism("steel", "z", [(s * 0.5, 3.0), (s * 0.73, 3.0), (s * 0.73, 3.04), (s * 0.6, 3.13), (s * 0.5, 3.13)], z - 0.04, z + 0.04, 0.01)
        p.hose("polymer", [(s * 0.3, 3.02, 0.42), (s * 0.36, 3.1, 0.64), (s * 0.66, 3.02, 0.6), (s * 0.68, 2.85, 0.3)], 0.035)
        # Accumulators across the back.
        p.rod("alloy", (s * 0.08, 2.84, -0.69), (s * 0.56, 2.84, -0.69), 0.1, sides=12, round_m=0.03)
        p.box("steel", (s * 0.32 - 0.04, 2.72, -0.8), (s * 0.32 + 0.04, 2.95, -0.6), 0.012)


def strider_leg(p):
    # The hub is open on both sides, since one part serves as either leg.
    bore = [(-0.12, 0.215), (-0.34, 0.215), (-0.34, 0.31), (-0.24, 0.31), (-0.24, 0.36), (0.24, 0.36), (0.24, 0.31), (0.34, 0.31), (0.34, 0.215), (0.12, 0.215)]
    p.lathe("alloy", (0, 0, 0), (1, 0, 0), [(-0.12, 0), *bore, (0.12, 0)], 20, 0.012)
    p.bar("steel", (0, -0.16, -0.1), (0, KNEE[0] + 0.1, KNEE[1] + 0.06), (0.44, 0.56), (0.4, 0.42), 0.04)
    thigh = [(-0.24, 0.16), (-0.5, 0.02), (-0.94, -0.3), (-1.0, -0.46), (-0.9, -0.58), (-0.72, -0.52), (-0.34, -0.3), (-0.22, -0.1)]
    for s in SIDES:
        p.prism("paint", "x", thigh, s * 0.2, s * 0.29, 0.02)
        p.bolts("steel", [(s * 0.285, y, z) for y, z in ((-0.36, -0.04), (-0.84, -0.42))], (s, 0, 0), 0.045, 0.025)
        p.lathe("steel", (s * 0.32, *KNEE), (s, 0, 0), [(0, 0), (0, 0.2), (0.06, 0.18), (0.06, 0)], 12)
        p.lathe("steel", (s * 0.32, *ANKLE), (s, 0, 0), [(0, 0), (0, 0.15), (0.05, 0.13), (0.05, 0)], 12)
        # Over the knee from thigh to shin.
        p.hose("copper", [(s * 0.15, -0.72, -0.2), (s * 0.15, -1.0, -0.22), (s * 0.15, -1.3, -0.3), (s * 0.15, -1.5, -0.36)], 0.03)
        # Lugs that hold the shock absorber to the knee and to the shin.
        p.prism("steel", "x", [(-1.12, -0.9), (-1.16, -1.14), (-1.28, -1.16), (-1.36, -1.04), (-1.3, -0.9)], s * 0.12, s * 0.18, 0.012)
    p.lathe("alloy", (-0.34, *KNEE), (1, 0, 0), [(0, 0), (0, 0.3), (0.1, 0.3), (0.1, 0.34), (0.58, 0.34), (0.58, 0.3), (0.68, 0.3), (0.68, 0)], 20)
    p.bar("steel", (0, KNEE[0] - 0.1, KNEE[1] + 0.06), (0, ANKLE[0] + 0.06, ANKLE[1] - 0.03), (0.4, 0.44), (0.32, 0.32), 0.035)
    p.bar("paint", (0, -1.36, -0.33), (0, -2.0, 0.1), (0.46, 0.13), (0.36, 0.13), 0.025)
    p.bar("steel", (0, -1.451, -0.186), (0, -1.831, 0.07), (0.08, 0.05), round_m=0.012)
    p.rod("alloy", (-0.2, -1.25, -1.05), (0.2, -1.25, -1.05), 0.05, sides=8)
    p.lathe("polymer", (0, -1.25, -1.05), (0, -0.5, 0.28), [(0, 0), (0, 0.1), (0.06, 0.1), (0.06, 0.13), (0.14, 0.13), (0.14, 0.11), (0.5, 0.11), (0.5, 0.13), (0.57, 0.13), (0.57, 0)], 12)
    p.rod("alloy", (0, -1.74, -0.775), (0, -2.3, -0.42), 0.06, sides=10)
    p.box("steel", (-0.12, -2.42, -0.5), (0.12, -2.22, -0.32), 0.03)
    p.lathe("alloy", (-0.33, *ANKLE), (1, 0, 0), [(0, 0), (0, 0.2), (0.08, 0.2), (0.08, 0.24), (0.58, 0.24), (0.58, 0.2), (0.66, 0.2), (0.66, 0)], 16)
    # The foot.
    p.prism("steel", "x", [(-2.67, -0.5), (-2.67, 0.62), (-2.52, 0.62), (-2.38, 0.32), (-2.38, -0.3), (-2.5, -0.5)], -0.4, 0.4, 0.035)
    for s in SIDES:
        p.prism("steel", "x", [(-2.56, -0.26), (-2.56, 0.36), (-2.36, 0.22), (-2.2, 0.14), (-2.2, -0.04), (-2.36, -0.14)], s * 0.32, s * 0.43, 0.02)
        x = s * 0.265
        p.loft("steel", [(x + a, y, 0.56) for a, y in ((-0.2, -2.67), (0.2, -2.67), (0.2, -2.46), (-0.2, -2.46))],
               [(x + a, y, 1.12) for a, y in ((-0.17, -2.67), (0.17, -2.67), (0.17, -2.56), (-0.17, -2.56))], 0.025)
        p.box("alloy", (x - 0.1, -2.71, 1.06), (x + 0.1, -2.6, 1.2), 0.025)
        for z0, z1 in ((0.55, 0.74), (0.79, 0.95), (1.0, 1.15)):
            p.box("polymer", (x - 0.215, -2.75, z0), (x + 0.215, -2.65, z1), 0.015)
    for z0, z1 in ((-0.5, -0.2), (-0.14, 0.14), (0.2, 0.5)):
        p.box("polymer", (-0.42, -2.75, z0), (0.42, -2.65, z1), 0.015)
    p.loft("steel", [(a, y, -0.46) for a, y in ((-0.24, -2.67), (0.24, -2.67), (0.24, -2.46), (-0.24, -2.46))],
           [(a, y, -1.16) for a, y in ((-0.2, -2.67), (0.2, -2.67), (0.2, -2.57), (-0.2, -2.57))], 0.025)
    for z0, z1 in ((-1.2, -0.96), (-0.9, -0.66)):
        p.box("polymer", (-0.24, -2.75, z0), (0.24, -2.65, z1), 0.015)


def yard_torso(p):
    p.prism("steel", "y", [(-1.2, -1.2), (-1.1, -1.3), (1.1, -1.3), (1.2, -1.2), (1.2, 0.9), (0.95, 1.2), (-0.95, 1.2), (-1.2, 0.9)], 0, 0.15, 0.025)
    for s in SIDES:
        # Sills, posts and top rails: the rear is open between them.
        p.prism("paint", "x", [(0.02, -1.26), (0.02, 0.62), (0.2, 0.62), (0.42, 0.36), (0.42, -1.26)], s * 1.13, s * 1.27, 0.025)
        p.box("alloy", (s * 1.2 - 0.09, 0.2, -0.75), (s * 1.2 + 0.09, 0.3, -0.35), 0.015)
        p.box("steel", (s * 1.15 - 0.1, 0.12, -1.29), (s * 1.15 + 0.1, 2.3, -1.07))
        p.box("steel", (s * 1.15 - 0.1, 0.12, 0.12), (s * 1.15 + 0.1, 2.3, 0.34))
        p.box("steel", (s * 1.15 - 0.12, 2.26, -1.3), (s * 1.15 + 0.12, 2.42, 0.42))
        p.prism("steel", "x", [(1.9, -1.1), (2.28, -1.1), (2.28, -0.72), (2.2, -0.72)], s * 1.12, s * 1.18, 0.012)
        p.prism("steel", "x", [(1.9, 0.14), (2.28, 0.14), (2.28, -0.24), (2.2, -0.24)], s * 1.12, s * 1.18, 0.012)
        # Roof fins in a tray. The mast's pad takes the place of three on the left.
        p.box("steel", (s * 1.0 - 0.3, 2.38, -1.28), (s * 1.0 + 0.3, 2.45, 0.02), 0.012)
        for fin in range(4 if s > 0 else 7):
            z = -1.22 + fin * 0.18
            p.box("alloy", (s * 1.0 - 0.27, 2.43, z), (s * 1.0 + 0.27, 2.6 if fin % 6 else 2.57, z + 0.05), 0)
        # The shoulder: a casting, and a bearing in line with the drum of the arm that hangs from it.
        p.loft("steel", [(s * 1.04, y, z) for y, z in ((1.24, -0.3), (1.24, 0.52), (2.3, 0.46), (2.3, -0.42), (1.7, -0.46))],
               [(s * 1.4, y, z) for y, z in ((1.3, -0.14), (1.3, 0.44), (2.14, 0.34), (2.14, -0.28), (1.7, -0.34))], 0.035)
        p.prism("paint", "z", [(s * 1.06, 2.28), (s * 1.06, 2.4), (s * 1.34, 2.36), (s * 1.48, 2.16), (s * 1.48, 2.06), (s * 1.3, 2.2)], -0.4, 0.44, 0.02)
        p.lathe("alloy", (s * 1.3, 1.62, 0.15), (s, 0, 0), [(0, 0), (0, 0.3), (0.12, 0.3), (0.12, 0.35), (0.2, 0.35), (0.2, 0)], 24, 0.004)
    p.box("alloy", (0.74, 2.42, -0.56), (1.26, 2.6, -0.04), 0.02)
    p.box("steel", (-1.06, 2.27, -1.29), (1.06, 2.41, -1.13))
    # What the cells stand on. The rail over the tank is thin: there are 5 cm between the two.
    p.box("steel", (-1.06, 1.05, -1.24), (1.06, 1.1, -1.1), 0.012)
    p.box("steel", (-1.0, 0.96, -0.4), (1.0, 1.1, -0.28), 0.015)
    for s in SIDES:
        p.box("steel", (s * 1.02 - 0.08, 0.99, -0.42), (s * 1.02 + 0.08, 1.12, 0.2), 0.015)
        p.prism("steel", "z", [(s * 1.06, 0.8), (s * 1.06, 1.06), (s * 0.7, 1.06)], -1.21, -1.13, 0.01)
    # The cab, over the belly that holds it up.
    p.loft("steel", [(x, y, 0.4) for x, y in ((-0.82, 0.13), (0.82, 0.13), (0.82, 1.24), (-0.82, 1.24))],
           [(x, y, 1.2) for x, y in ((-0.7, 0.13), (0.7, 0.13), (0.74, 1.24), (-0.74, 1.24))], 0.05)
    for y in (0.62, 0.74, 0.86, 0.98):
        p.box("polymer", (-0.4, y, 1.16), (0.4, y + 0.07, 1.225), 0.01)
    p.prism("paint", "x", [(1.2, 0.3), (1.2, 1.14), (1.34, 1.22), (1.86, 1.24), (2.46, 1.02), (2.56, 0.86), (2.56, 0.3)], -0.92, 0.92, 0.045)
    front = lambda y, out: 1.24 - (y - 1.86) * 0.22 / 0.6 + out      # the windscreen's slope
    for x0, x1 in ((-0.76, -0.05), (0.05, 0.76)):
        p.loft("polymer", [(x0, 1.94, front(1.94, -0.03)), (x1, 1.94, front(1.94, -0.03)), (x1, 2.38, front(2.38, -0.03)), (x0, 2.38, front(2.38, -0.03))],
               [(x0, 1.94, front(1.94, 0.02)), (x1, 1.94, front(1.94, 0.02)), (x1, 2.38, front(2.38, 0.02)), (x0, 2.38, front(2.38, 0.02))], 0.015)
    p.loft("paint", [(-0.84, 2.42, 0.94), (0.84, 2.42, 0.94), (0.84, 2.54, 0.86), (-0.84, 2.54, 0.86)],
           [(-0.8, 2.4, 1.2), (0.8, 2.4, 1.2), (0.8, 2.45, 1.2), (-0.8, 2.45, 1.2)], 0.015)
    for s in SIDES:
        p.prism("polymer", "x", [(1.92, 0.56), (1.92, 1.1), (2.36, 0.94), (2.36, 0.56)], s * 0.88, s * 0.945, 0.015)
        p.box("alloy", (s * 0.94 - 0.03, 1.72, 0.62), (s * 0.94 + 0.03, 1.77, 0.82), 0.01)
        # Lamps, and the lugs that an armour plate bolts to.
        p.lathe("ceramic", (s * 0.56, 1.5, 1.2), (0, 0, 1), [(0, 0), (0, 0.11), (0.055, 0.1), (0.075, 0.06), (0.08, 0)], 12)
        for x, y in ((0.8, 1.64), (0.6, 0.4)):
            p.box("steel", (s * x - 0.1, y - 0.1, 1.12), (s * x + 0.1, y + 0.1, 1.25), 0.02)
            p.lathe("alloy", (s * x, y, 1.23), (0, 0, 1), [(0, 0), (0, 0.07), (0.07, 0.06), (0.07, 0)], 8)
    p.lathe("steel", (-0.35, 2.54, 0.6), (0, 1, 0), [(0, 0), (0, 0.22), (0.05, 0.2), (0.05, 0)], 12)


def cell_pack(p):
    plate = [(-0.6, -0.42), (-0.52, -0.5), (0.52, -0.5), (0.6, -0.42), (0.6, 0.42), (0.52, 0.5), (-0.52, 0.5), (-0.6, 0.42)]
    p.prism("steel", "y", plate, 0, 0.13, 0.02)
    # The top is open, so that the terminal on each cell and the bars that join them show.
    for s in SIDES:
        p.box("steel", (-0.56, 0.72, s * 0.455 - 0.035), (0.56, 0.8, s * 0.455 + 0.035), 0.012)
        p.box("steel", (s * 0.545 - 0.035, 0.72, -0.45), (s * 0.545 + 0.035, 0.8, 0.45), 0.012)
    cells = (-0.36, 0, 0.36)
    for x in cells:
        for z in (-0.22, 0.22):
            p.lathe("ceramic", (x, 0.11, z), (0, 1, 0), [(0, 0), (0, 0.172), (0.03, 0.172), (0.05, 0.16), (0.07, 0.172), (0.46, 0.172), (0.46, 0)], 14, 0.01)
            p.lathe("cell-chemistry", (x, 0.56, z), (0, 1, 0), [(0, 0), (0, 0.178), (0.21, 0.178), (0.27, 0.13), (0.27, 0)], 14, 0.012)
            p.lathe("copper", (x, 0.82, z), (0, 1, 0), [(0, 0), (0, 0.075), (0.06, 0.075), (0.06, 0)], 10, 0.008)
            p.bolts("steel", [(x, 0.925, z)], (0, 1, 0), 0.042, 0.035)
    # The cells in series: across, along, across, along, across.
    for x in cells:
        p.box("copper", (x - 0.05, 0.875, -0.28), (x + 0.05, 0.93, 0.28), 0.012)
    p.box("copper", (-0.4, 0.87, 0.175), (0.04, 0.925, 0.265), 0.012)
    p.box("copper", (-0.04, 0.87, -0.265), (0.4, 0.925, -0.175), 0.012)
    # The two posts that the frame's cables take.
    for x in SIDES:
        p.box("steel", (x * 0.44 - 0.08, 0.76, 0.36), (x * 0.44 + 0.08, 0.86, 0.5), 0.015)
        p.rod("copper", (x * 0.44, 0.84, 0.43), (x * 0.44, 1.0, 0.43), 0.045, sides=8)
    bolt = [(0.6, 0.03), (0.44, 0.1), (0.44, 0.02), (0.28, 0.0), (0.42, -0.1), (0.42, -0.02)]
    for s in SIDES:
        p.box("paint", (s * 0.57 - 0.015, 0.24, -0.26), (s * 0.57 + 0.015, 0.64, 0.26), 0.008)
        p.prism("cell-chemistry", "x", bolt, s * 0.575, s * 0.6, 0)
        for z in SIDES:
            p.box("steel", (s * 0.545 - 0.035, 0.1, z * 0.455 - 0.035), (s * 0.545 + 0.035, 0.76, z * 0.455 + 0.035), 0.01)
            p.box("steel", (s * 0.565 - 0.015, 0.4, z * 0.34 - 0.1), (s * 0.565 + 0.015, 0.46, z * 0.34 + 0.1), 0.006)


def lift_upper_arm(p):
    y, z = ELBOW
    p.lathe("alloy", (0, -0.16, 0), (0, 1, 0), [(0, 0), (0, 0.25), (0.08, 0.25), (0.16, 0.18), (0.16, 0)], 16, 0.015)
    # The drum's flat ends face the torso's bearing, on whichever side the arm hangs.
    p.lathe("alloy", (-0.4, -0.36, 0), (1, 0, 0), [(0.02, 0), (0.02, 0.19), (0, 0.21), (0, 0.35), (0.09, 0.35), (0.09, 0.31), (0.71, 0.31), (0.71, 0.35), (0.8, 0.35), (0.8, 0.21), (0.78, 0.19), (0.78, 0)], 24, 0.004)
    p.prism("steel", "x", [(-0.08, -0.16), (-0.08, 0.18), (-0.2, 0.31), (-0.5, 0.33), (-0.66, 0.2), (-0.66, -0.24), (-0.5, -0.33), (-0.2, -0.28)], -0.27, 0.27, 0.035)
    p.prism("paint", "x", [(-0.12, 0.22), (-0.2, 0.34), (-0.54, 0.35), (-0.78, 0.18), (-0.76, 0.12), (-0.5, 0.26)], -0.22, 0.22, 0.02)
    p.bar("steel", (0, -0.5, -0.02), (0, -0.79, -0.06), (0.4, 0.42), (0.5, 0.34), 0.03)
    cheek = hull([(-0.62, 0.12), (-0.62, -0.2), *arc((y, z), 0.25 / math.cos(math.radians(15)), 15, 345, 12)])
    for s in SIDES:
        p.prism("steel", "x", cheek, s * 0.24, s * 0.34, 0.02)
        p.lathe("alloy", (s * 0.33, y, z), (s, 0, 0), [(0, 0), (0, 0.14), (0.05, 0.12), (0.05, 0)], 12)
        p.prism("paint", "x", [(-0.73, 0.13), (-0.73, -0.2), (-0.8, -0.24), (-0.9, -0.24), (-0.95, -0.16), (-0.93, 0.0), (-0.95, 0.08), (-0.88, 0.14)], s * 0.33, s * 0.365, 0.012)
    p.prism("paint", "x", [(-0.7, 0.14), (-0.7, 0.21), (-0.8, 0.2), (-0.87, 0.15), (-0.83, 0.1)], -0.22, 0.22, 0.012)
    # The piston that bends the elbow, and its feed.
    p.box("steel", (-0.09, -0.56, -0.4), (0.09, -0.42, -0.24), 0.02)
    p.lathe("polymer", (0, -0.46, -0.32), (0, -0.5, -0.03), [(0, 0), (0, 0.065), (0.3, 0.065), (0.3, 0.078), (0.35, 0.078), (0.35, 0)], 12)
    p.rod("alloy", (0, -0.79, -0.34), (0, -1.08, -0.385), 0.03, sides=8)
    p.box("steel", (-0.31, -1.13, -0.42), (0.31, -1.03, -0.355), 0.015)
    for s in SIDES:
        p.box("steel", (s * 0.29 - 0.035, -1.13, -0.4), (s * 0.29 + 0.035, -1.03, -0.3), 0.012)
    p.hose("copper", [(0.17, -0.4, -0.24), (0.17, -0.45, -0.37), (0.17, -0.68, -0.37), (0.17, -0.75, -0.18)], 0.03)


def lift_forearm(p):
    p.lathe("alloy", (-0.24, 0, 0), (1, 0, 0), [(0, 0), (0, 0.25), (0.1, 0.25), (0.1, 0.22), (0.38, 0.22), (0.38, 0.25), (0.48, 0.25), (0.48, 0)], 20)
    p.bar("paint", (0, -0.12, 0.02), (0, -0.46, 0.09), (0.42, 0.42), (0.34, 0.32), 0.035)
    for s in SIDES:
        for k in range(3):
            p.box("polymer", (s * 0.18 - 0.02, -0.28 - k * 0.055, -0.04), (s * 0.18 + 0.02, -0.255 - k * 0.055, 0.14), 0.006)
    # The wrist: a collar, and the yoke that the two jaws hang from. Between them it is open, for a tool's shank or for what they hold.
    p.lathe("alloy", (0, -0.44, 0.09), (0, -1, 0), [(0, 0), (0, 0.2), (0.05, 0.2), (0.05, 0.17), (0.09, 0.17), (0.09, 0.2), (0.13, 0.2), (0.13, 0)], 16)
    p.box("steel", (-0.31, -0.62, -0.04), (0.31, -0.55, 0.22), 0.02)
    # Each jaw is a claw with two talons that close on one another. The pads' faces are 0.2 m out, where a shank has its flat sides.
    claw = [(-0.585, -0.05), (-0.585, 0.23), (-0.66, 0.34), (-0.74, 0.4), (-0.8, 0.4), (-0.92, 0.33), (-0.92, 0.27), (-0.79, 0.28), (-0.73, 0.22), (-0.71, 0.1), (-0.73, -0.02),
            (-0.79, -0.09), (-0.92, -0.07), (-0.92, -0.13), (-0.78, -0.21), (-0.66, -0.16)]
    for s in SIDES:
        p.prism("steel", "x", claw, s * 0.222, s * 0.31, 0.014)
        p.prism("polymer", "x", [(-0.6, -0.02), (-0.6, 0.2), (-0.72, 0.17), (-0.83, 0.13), (-0.83, 0.05), (-0.72, 0.01)], s * 0.2, s * 0.226, 0.004)
        p.lathe("alloy", (s * 0.3, -0.635, 0.09), (s, 0, 0), [(0, 0), (0, 0.055), (0.04, 0.045), (0.04, 0)], 8)
    p.hose("copper", [(0.12, -0.14, -0.15), (0.12, -0.2, -0.22), (0.12, -0.42, -0.16), (0.12, -0.5, -0.06)], 0.028)


def cutter_head(p):
    # The shank is 0.4 m across where the jaws grip it; the casing starts in front of them.
    p.prism("steel", "x", [(0, -0.26), (0, 0.1), (-0.2, 0.1), (-0.4, -0.04), (-0.4, -0.29), (-0.12, -0.3)], -0.2, 0.2, 0.02)
    p.prism("paint", "x", [(-0.07, -0.03), (-0.07, 0.08), (-0.16, 0.16), (-0.5, 0.16), (-0.58, 0.06), (-0.58, -0.24), (-0.5, -0.3), (-0.35, -0.3)], -0.28, 0.28, 0.03)
    p.prism("steel", "x", [(-0.26, -0.19), (-0.26, 0.04), (-0.4, 0.04), (-0.4, -0.26), (-0.32, -0.26)], -0.3, 0.3, 0.015)
    p.lathe("steel", (0, -0.34, 0.14), (0, 0, 1), [(0, 0), (0, 0.23), (0.05, 0.23), (0.05, 0)], 16)
    ribs = [q for k in range(4) for q in ((0.02 + k * 0.065, 0.14 - k * 0.012), (0.02 + k * 0.065, 0.195 - k * 0.012), (0.05 + k * 0.065, 0.195 - k * 0.012), (0.05 + k * 0.065, 0.14 - k * 0.012))]
    p.lathe("copper", (0, -0.34, 0.17), (0, 0, 1), [(0, 0), (0, 0.15), *ribs, (0.29, 0.1), (0.29, 0)], 16, 0.006)
    p.lathe("ceramic", (0, -0.34, 0.44), (0, 0, 1), [(0, 0), (0, 0.105), (0.05, 0.1), (0.16, 0.045), (0.16, 0)], 12)
    # Two rollers that hold the nozzle off the metal as it is cut.
    for s in SIDES:
        p.bar("steel", (s * 0.22, -0.48, 0.06), (s * 0.22, -0.6, 0.45), (0.04, 0.1), (0.04, 0.07), 0.01)
        p.lathe("polymer", (s * 0.13, -0.6, 0.46), (s, 0, 0), [(0, 0), (0, 0.1), (0.07, 0.1), (0.07, 0)], 14, 0.012)
        p.hose("polymer", [(s * 0.16, -0.1, 0.05), (s * 0.16, -0.06, 0.24), (s * 0.15, -0.2, 0.33), (s * 0.1, -0.28, 0.33)], 0.03)
    p.rod("steel", (-0.23, -0.6, 0.46), (0.23, -0.6, 0.46), 0.025, sides=8, round_m=0.004)
    for s in SIDES:
        p.bolts("steel", [(s * 0.275, y, z) for y, z in ((-0.2, 0.06), (-0.5, 0.06), (-0.5, -0.2))], (s, 0, 0), 0.03, 0.02)


def sensor_mast(p):
    p.lathe("alloy", (0, 0, 0), (0, 1, 0), [(0, 0), (0, 0.22), (0.05, 0.22), (0.1, 0.12), (0.16, 0.085), (0.5, 0.07), (0.5, 0.09), (0.56, 0.09), (0.56, 0.06), (0.8, 0.06), (0.8, 0)], 16)
    p.bolts("steel", [(0.17 * math.cos(math.radians(a)), 0.045, 0.17 * math.sin(math.radians(a))) for a in range(30, 360, 60)], (0, 1, 0), 0.025, 0.03)
    p.box("steel", (-0.1, 0.72, -0.1), (0.1, 0.79, 0.1), 0.015)
    p.prism("polymer", "x", [(0.78, -0.16), (0.78, 0.12), (0.84, 0.17), (1.08, 0.17), (1.12, 0.12), (1.12, -0.12), (1.06, -0.2), (0.86, -0.2)], -0.32, 0.32, 0.02)
    p.prism("alloy", "x", [(1.1, -0.2), (1.1, 0.25), (1.135, 0.25), (1.16, 0.2), (1.16, -0.17), (1.14, -0.2)], -0.35, 0.35, 0.01)
    for s in SIDES:
        p.prism("steel", "x", [(0.82, -0.12), (0.82, 0.1), (1.12, 0.1), (1.12, -0.12)], s * 0.31, s * 0.345, 0.01)
    for x, r, reach in ((-0.15, 0.135, 0.08), (0.18, 0.08, 0.06)):
        p.lathe("alloy", (x, 0.95, 0.15), (0, 0, 1), [(0, 0), (0, r), (reach, r), (reach, r * 0.8), (reach - 0.025, r * 0.76), (reach - 0.025, 0)], 16, 0.006)
        p.lathe("electronics", (x, 0.95, 0.153), (0, 0, 1), [(0, 0), (0, r * 0.7), (reach - 0.023, r * 0.7), (reach - 0.008, r * 0.4), (reach - 0.003, 0)], 12, 0.004)
    for k in range(4):
        p.box("electronics", (-0.26 + k * 0.14, 0.86, -0.23), (-0.18 + k * 0.14, 1.06, -0.17), 0.01)
    p.lathe("alloy", (0.28, 1.15, -0.1), (0, 1, 0), [(0, 0), (0, 0.035), (0.05, 0.03), (0.06, 0.014), (0.25, 0.01), (0.25, 0)], 8, 0.004)
    p.lathe("steel", (-0.22, 1.15, -0.05), (0, 1, 0), [(0, 0), (0, 0.11), (0.05, 0.11), (0.1, 0.08), (0.13, 0)], 12)
    p.hose("polymer", [(0.05, 0.74, -0.08), (0.08, 0.6, -0.17), (0.07, 0.3, -0.13), (0.04, 0.12, -0.09)], 0.02)


def front_plate(p):
    outline = [(-0.8, -1), (0.8, -1), (1.2, -0.55), (1.2, 0.6), (0.85, 1), (-0.85, 1), (-1.2, 0.6), (-1.2, -0.55)]
    p.prism("paint", "z", outline, 0, 0.07, 0.02)
    # A raised rim, in lengths that leave the corners open.
    for (x0, y0), (x1, y1) in zip(outline, outline[1:] + outline[:1]):
        a, b = Vector((x0, y0, 0)), Vector((x1, y1, 0))
        along = (b - a).normalized()
        inward = Vector((-along.y, along.x, 0))
        a, b = a + along * 0.06 + inward * 0.015, b - along * 0.06 + inward * 0.015
        p.loft("steel", [a + Vector((0, 0, 0.06)), b + Vector((0, 0, 0.06)), b + inward * 0.07 + Vector((0, 0, 0.06)), a + inward * 0.07 + Vector((0, 0, 0.06))],
               [a + Vector((0, 0, 0.1)), b + Vector((0, 0, 0.1)), b + inward * 0.07 + Vector((0, 0, 0.1)), a + inward * 0.07 + Vector((0, 0, 0.1))], 0.012)
    for s in SIDES:
        p.box("steel", (s * 0.72 - 0.06, -0.84, 0.06), (s * 0.72 + 0.06, 0.84, 0.12), 0.018)
        p.lathe("steel", (s * 0.4, 0.78, 0.06), (0, 0, 1), [(0, 0.045), (0, 0.1), (0.055, 0.1), (0.055, 0.045)], 12, 0.012, ring=True)
        p.bolts("alloy", [(s * 1.0, y, 0.065) for y in (-0.42, 0, 0.42)] + [(s * 0.4, y, 0.065) for y in (-0.7,)], (0, 0, 1), 0.055, 0.04)
    for y in (-0.44, 0.5):
        p.box("steel", (-0.68, y - 0.055, 0.06), (0.68, y + 0.055, 0.115), 0.018)
    # A second thickness over the middle.
    p.prism("paint", "z", [(-0.5, -0.3), (0.5, -0.3), (0.58, -0.2), (0.58, 0.26), (0.5, 0.36), (-0.5, 0.36), (-0.58, 0.26), (-0.58, -0.2)], 0.05, 0.11, 0.025)


def fuel_tank(p):
    y = 0.42
    dome = [(0.27, 0.385), (0.36, 0.368), (0.43, 0.315), (0.475, 0.225), (0.495, 0.115), (0.5, 0)]
    p.lathe("paint", (0, y, 0), (1, 0, 0), [(-t, r) for t, r in dome[::-1]] + dome, 24)
    for s in SIDES:
        p.lathe("steel", (s * 0.2 - 0.035, y, 0), (1, 0, 0), [(0, 0), (0, 0.4), (0.07, 0.4), (0.07, 0)], 24, 0.01)
        saddle = [(0, -0.36), (0, 0.36), (0.1, 0.36), (0.22, 0.31), *[(y - 0.37 * math.cos(math.radians(a)), 0.37 * math.sin(math.radians(a))) for a in (45, 22, 0, -22, -45)], (0.22, -0.31), (0.1, -0.36)]
        p.prism("steel", "x", saddle, s * 0.2 - 0.06, s * 0.2 + 0.06, 0.012)
        p.box("alloy", (s * 0.2 - 0.03, 0.78, -0.07), (s * 0.2 + 0.03, 0.84, 0.07), 0.012)
        # A weld round each end.
        p.lathe("paint", (s * 0.29 - 0.012, y, 0), (1, 0, 0), [(0, 0), (0, 0.393), (0.024, 0.393), (0.024, 0)], 24, 0.008)
    p.lathe("alloy", (0, 0.76, 0), (0, 1, 0), [(0, 0), (0, 0.105), (0.065, 0.105), (0.065, 0.07), (0.1, 0.07), (0.1, 0)], 12)
    p.lathe("polymer", (0, 0.84, 0), (0, 1, 0), [(0, 0), (0, 0.09), (0.06, 0.08), (0.06, 0)], 10)
    p.hose("copper", [(0.08, 0.14, -0.22), (0.08, 0.12, -0.36), (0.42, 0.12, -0.36), (0.45, 0.28, -0.3)], 0.03)
    p.box("alloy", (-0.04, 0.28, 0.36), (0.04, 0.56, 0.392), 0.008)
    p.box("polymer", (-0.02, 0.32, 0.37), (0.02, 0.52, 0.4), 0.004)


def ammo_bin(p):
    p.prism("steel", "y", [(-0.5, -0.36), (-0.46, -0.4), (0.46, -0.4), (0.5, -0.36), (0.5, 0.36), (0.46, 0.4), (-0.46, 0.4), (-0.5, 0.36)], 0, 0.1, 0.015)
    for s in SIDES:
        p.box("paint", (s * 0.46 - 0.02, 0.08, -0.36), (s * 0.46 + 0.02, 0.6, 0.36), 0.01)
        p.box("paint", (-0.46, 0.08, s * 0.36 - 0.02), (0.46, 0.6, s * 0.36 + 0.02), 0.01)
        # The rim, and a band round the middle.
        p.box("steel", (s * 0.465 - 0.035, 0.57, -0.4), (s * 0.465 + 0.035, 0.63, 0.4), 0.012)
        p.box("steel", (-0.44, 0.57, s * 0.365 - 0.035), (0.44, 0.63, s * 0.365 + 0.035), 0.012)
        p.box("steel", (-0.44, 0.3, s * 0.385 - 0.012), (0.44, 0.36, s * 0.385 + 0.012), 0.005)
        p.box("steel", (s * 0.485 - 0.012, 0.3, -0.34), (s * 0.485 + 0.012, 0.36, 0.34), 0.005)
        for z in SIDES:
            p.box("steel", (s * 0.465 - 0.035, 0.07, z * 0.365 - 0.035), (s * 0.465 + 0.035, 0.59, z * 0.365 + 0.035), 0.012)
        p.box("alloy", (s * 0.15 - 0.04, 0.44, 0.37), (s * 0.15 + 0.04, 0.58, 0.4), 0.008)
    for x in (-0.33, -0.165, 0, 0.165, 0.33):
        for z in (-0.22, 0, 0.22):
            p.lathe("copper", (x, 0.09, z), (0, 1, 0), [(0, 0), (0, 0.068), (0.58, 0.068), (0.63, 0.055), (0.65, 0.055), (0.65, 0)], 8, 0.006)
            p.lathe("steel", (x, 0.73, z), (0, 1, 0), [(0, 0), (0, 0.05), (0.07, 0.046), (0.13, 0.028), (0.17, 0.01), (0.17, 0)], 8, 0.004)


# ---- tools, a sensor, and what is left of a wreck ----------------------------
SHANK = [(0, -0.26), (0, 0.1), (-0.2, 0.1), (-0.4, -0.04), (-0.4, -0.29), (-0.12, -0.3)]      # the cutter head's, which the jaws grip
# The torso's pieces that span it from side to side, which the middle chunk is lost without: the cross-beam behind the power bay and
# the two rails that the cells stand on. A millimetre wider than each, so that the box holds every corner.
TORSO_SPANS = (((-1.061, 2.269, -1.291), (1.061, 2.411, -1.129)), ((-1.061, 1.049, -1.241), (1.061, 1.101, -1.099)),
               ((-1.001, 0.959, -0.401), (1.001, 1.101, -0.279)))
TORSO_CUT = 0.6     # where the game cuts the torso into three
STUMP_SLANT = ((0, 0.45, 0.89), (0, -0.7, -0.45))   # the stump's break: a normal toward the hub, and a point of the plane
STUMP_FLOOR = -1.6  # y: below it the cut leg keeps nothing but its foot


def breaker_saw(p):
    p.prism("steel", "x", SHANK, -0.2, 0.2, 0.02)
    # The blade, on edge across the front, its arbor below the shank's front.
    hub = (-0.5, 0.47)
    # Coarse raked teeth, few enough to read from the game's camera: each a long back up to its point and a short face down into a
    # round gullet, so that the outline is a saw's and not a gear's.
    teeth = []
    for k in range(18):
        a = 2 * math.pi * k / 18
        for r, da in ((0.31, 0.0), (0.4, 0.78), (0.335, 0.86), (0.31, 0.93)):
            teeth.append((hub[0] + r * math.sin(a + da * 2 * math.pi / 18), hub[1] + r * math.cos(a + da * 2 * math.pi / 18)))
    p.prism("steel", "x", teeth[::-1], -0.012, 0.012, 0.002)
    p.lathe("alloy", (-0.03, *hub), (1, 0, 0), [(0, 0), (0, 0.075), (0.06, 0.075), (0.06, 0)], 16, 0.008)
    # The guard's rim over the top and back of the blade, open at the front and below where it cuts, leaving the blade's faces bare.
    # Angles run from up (+Y) to forward (+Z).
    p.prism("paint", "x", arc(hub, 0.445, -150, 25, 16) + arc(hub, 0.41, 25, -150, 16), -0.04, 0.04, 0.008)
    # The motor sits up by the shank on the blade's -x side, away from the game's camera, and drives the arbor through a belt under a
    # cover; a bearing cap holds the arbor's +x end.
    pulley = (-0.2, 0.25)
    p.prism("paint", "x", hull(arc(hub, 0.1, 0, 345, 16) + arc(pulley, 0.11, 0, 345, 16)), -0.1, -0.028, 0.006)
    ribs = [q for k in range(4) for q in ((0.03 + k * 0.04, 0.12), (0.03 + k * 0.04, 0.14), (0.05 + k * 0.04, 0.14), (0.05 + k * 0.04, 0.12))]
    p.lathe("copper", (-0.1, *pulley), (-1, 0, 0), [(0, 0), (0, 0.12), *ribs, (0.175, 0.12), (0.175, 0)], 16, 0.006)
    p.lathe("alloy", (-0.27, *pulley), (-1, 0, 0), [(0, 0), (0, 0.135), (0.012, 0.135), (0.02, 0.09), (0.02, 0)], 16, 0.005)
    p.lathe("steel", (0.028, *hub), (1, 0, 0), [(0, 0), (0, 0.11), (0.14, 0.1), (0.212, 0.06), (0.212, 0)], 16, 0.01)
    p.hose("polymer", [(-0.16, -0.06, 0.04), (-0.2, -0.1, 0.12), (-0.22, -0.16, 0.16), (-0.22, -0.2, 0.2)], 0.025)


def parting_torch(p):
    p.prism("steel", "x", [(0, -0.245), (0, 0.1), (-0.2, 0.1), (-0.4, -0.04), (-0.4, -0.245)], -0.2, 0.2, 0.005)
    # A manifold on the shank's front, and the lance it feeds, forward and down.
    p.box("steel", (-0.07, -0.36, 0.08), (0.07, -0.2, 0.2), 0.015)
    p.rod("copper", (0, -0.3, 0.19), (0, -0.33, 0.6), 0.04, 0.035, 12)
    p.lathe("ceramic", (0, -0.3285, 0.56), (0, -0.03, 0.4), [(0, 0), (0, 0.06), (0.12, 0.025), (0.14, 0)], 12)
    # A valve block part way down the lance, and the shank's bolts.
    p.lathe("alloy", (0, -0.31, 0.36), (0, -0.0075, 0.1), [(0, 0), (0, 0.055), (0.06, 0.055), (0.06, 0)], 10, 0.006)
    p.bolts("steel", [(0.2, y, z) for y in (-0.12, -0.2) for z in (0.02, 0.07)], (1, 0, 0), 0.02, 0.012)
    p.bolts("steel", [(-0.2, y, z) for y in (-0.12, -0.2) for z in (0.02, 0.07)], (-1, 0, 0), 0.02, 0.012)
    # The two gas bottles that stand either side of it, strapped to the shank, each with a regulator and its gauge.
    for s in SIDES:
        x = s * 0.15
        p.lathe("paint", (x, -0.58, 0.22), (0, 1, 0), [(0, 0), (0, 0.09), (0.42, 0.09), (0.47, 0.06), (0.49, 0.03), (0.49, 0)], 18, 0.02)
        p.lathe("alloy", (x, -0.1, 0.22), (0, 1, 0), [(0, 0), (0, 0.025), (0.07, 0.025), (0.07, 0.04), (0.09, 0.04), (0.09, 0)], 10, 0.005)
        p.box("alloy", (x - 0.03, -0.075, 0.235), (x + 0.03, -0.035, 0.29), 0.006)
        p.lathe("alloy", (x, -0.055, 0.285), (0, 0, 1), [(0, 0), (0, 0.03), (0.015, 0.03), (0.015, 0)], 12, 0.004)
        p.lathe("ceramic", (x, -0.055, 0.299), (0, 0, 1), [(0, 0), (0, 0.024), (0.004, 0.024), (0.004, 0)], 12, 0.001)
        p.hose("copper", [(x, -0.03, 0.22), (x * 0.6, -0.04, 0.16), (x * 0.3, -0.2, 0.15), (s * 0.06, -0.26, 0.15)], 0.014, 8)
    for y in (-0.48, -0.2):
        p.box("steel", (-0.245, y - 0.02, 0.1), (0.245, y + 0.02, 0.135), 0.008)


def survey_dish(p):
    p.lathe("alloy", (0, 0, 0), (0, 1, 0), [(0, 0), (0, 0.24), (0.06, 0.24), (0.06, 0)], 20, 0.01)
    p.bolts("steel", [(0.2 * math.cos(math.radians(a)), 0.055, 0.2 * math.sin(math.radians(a))) for a in range(0, 360, 60)], (0, 1, 0), 0.02, 0.017)
    p.lathe("polymer", (0, 0.06, 0), (0, 1, 0), [(0, 0), (0, 0.2), (0.04, 0.2), (0.04, 0)], 20, 0.005)
    p.lathe("alloy", (0, 0.1, 0), (0, 1, 0), [(0, 0), (0, 0.16), (0.08, 0.15), (0.1, 0.07), (0.82, 0.06), (0.82, 0)], 16, 0.01)
    # The yoke and the hinge the bowl tips on.
    for s in SIDES:
        p.box("paint", (s * 0.13 - 0.025, 0.82, -0.14), (s * 0.13 + 0.025, 1.0, 0.0), 0.01)
    p.box("paint", (-0.155, 0.8, -0.14), (0.155, 0.85, 0.0), 0.01)
    p.rod("steel", (-0.17, 0.95, -0.07), (0.17, 0.95, -0.07), 0.03, sides=10)
    # The bowl, a little over a metre across, looking forward and up.
    look = Vector((0, math.sin(math.radians(25)), math.cos(math.radians(25))))
    rim = Vector((0, 1.08, 0.15))
    vertex = rim - look * 0.15
    deep = 0.15 / 0.55 ** 2
    front = [(deep * r * r, r) for r in (0.55, 0.47, 0.39, 0.31, 0.23, 0.15, 0.07)]
    back = [(deep * r * r - 0.025, r) for r in (0.07, 0.15, 0.23, 0.31, 0.39, 0.47, 0.55)]
    p.lathe("alloy", vertex, look, [(-0.025, 0), *back, (0.15, 0.555), *front, (0, 0)], 28, 0.004, smooth_deg=20)
    p.lathe("steel", vertex - look * 0.02, -look, [(0, 0), (0, 0.12), (0.06, 0.08), (0.06, 0)], 12)
    # The feed, held in front of it on three struts.
    feed = rim + look * 0.36
    p.lathe("polymer", feed - look * 0.06, look, [(0, 0), (0, 0.045), (0.1, 0.06), (0.1, 0)], 10)
    across = Vector((0, look.z, -look.y))
    for a in (90, 210, 330):
        foot = rim + (Vector((1, 0, 0)) * math.cos(math.radians(a)) + across * math.sin(math.radians(a))) * 0.5 - look * 0.03
        p.rod("steel", foot, feed - look * 0.04, 0.012, sides=6)
    # The electronics behind, on a bracket from the post, and the cable down to the base.
    p.box("steel", (-0.04, 0.5, -0.3), (0.04, 0.58, 0.0), 0.01)
    p.box("electronics", (-0.17, 0.4, -0.56), (0.17, 0.72, -0.28), 0.02)
    p.box("alloy", (-0.12, 0.44, -0.575), (0.12, 0.68, -0.555), 0.005)
    p.hose("polymer", [(0.12, 0.42, -0.42), (0.14, 0.3, -0.3), (0.12, 0.16, -0.14)], 0.018)


def chunk(whole, *cuts, drop=()):
    """A piece of a part: the whole, less the pieces in the boxes `drop`, cut at each plane (normal, face) as the game cuts it."""
    def shape(p):
        whole(p)
        for box in drop:
            p.drop(*box)
        for normal, face in cuts:
            p.cut(normal, face)
    return shape


def strider_leg_stump(p):
    strider_leg(p)
    # Shot through the thigh above the knee. The break looks back more than down, so that a raised camera behind the leg sees it.
    normal, centre = Vector(STUMP_SLANT[0]).normalized(), Vector(STUMP_SLANT[1])
    p.cut(normal, normal.dot(centre), slabs=False)
    p.cut((0, 1, 0), STUMP_FLOOR, slabs=False)      # the foot, whose toes reach forward of the slant; nothing else is left below it
    # The beam's torn end: shards of uneven length round the rim of the break, splayed a little outward.
    out, wide = -normal, normal.cross(Vector((1, 0, 0)))
    for x, w, reach in ((-0.17, -0.24, 0.12), (-0.17, -0.06, 0.2), (-0.17, 0.12, 0.09), (-0.17, 0.24, 0.16), (-0.06, 0.24, 0.07),
                        (0.06, 0.24, 0.18), (0.17, 0.24, 0.1), (0.17, 0.08, 0.21), (0.17, -0.1, 0.08), (0.17, -0.24, 0.17),
                        (0.06, -0.24, 0.09), (-0.06, -0.24, 0.2)):
        at = centre + Vector((x, 0, 0)) + wide * w
        across = wide if abs(x) > 0.1 else Vector((1, 0, 0))
        side = (Vector((x, 0, 0)) + wide * w).normalized().cross(out).normalized()
        if abs(side.dot(across)) < 0.5:
            across = side
        flat = across.cross(out).normalized()
        base = at - out * 0.04
        tip = at + out * reach + (Vector((x, 0, 0)) + wide * w) * (reach * 0.6)
        p.loft("steel", [base + across * a * 0.05 + flat * b * 0.015 for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))],
               [tip + across * a * 0.006 + flat * b * 0.004 for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))], 0.002)
    # The side plates peeled outward and down from the break, and the lines that ran down the thigh, torn and hanging.
    for s in SIDES:
        p.bar("paint", (s * 0.245, -0.64, -0.4), (s * 0.32, -0.8, -0.58), (0.02, 0.17), (0.016, 0.15), 0.004)
        p.hose("copper", [(s * 0.15, -0.98, -0.22), (s * 0.15, -1.1, -0.25), (s * 0.13, -1.26, -0.3), (s * 0.11, -1.4, -0.24)], 0.03)
    p.hose("polymer", [(-0.04, -0.62, -0.4), (-0.06, -0.86, -0.58), (0.0, -1.1, -0.86), (0.06, -1.22, -0.94)], 0.02)


# The content's `extent_m` of each part, copied from `content/core.json`; check_mech_content.py compares them.
EXTENTS = {
    "strider_hips": ([-1.0, 2.5, -0.8], [1.0, 3.4, 0.8]),
    "strider_leg": ([-0.48, -2.75, -1.2], [0.48, 0.36, 1.2]),
    "yard_torso": ([-1.5, 0, -1.3], [1.5, 2.6, 1.3]),
    "cell_pack": ([-0.6, 0, -0.5], [0.6, 1.0, 0.5]),
    "lift_upper_arm": ([-0.4, -1.33, -0.42], [0.4, 0, 0.35]),
    "lift_forearm": ([-0.34, -0.92, -0.25], [0.34, 0.25, 0.4]),
    "cutter_head": ([-0.3, -0.7, -0.3], [0.3, 0, 0.6]),
    "sensor_mast": ([-0.35, 0, -0.25], [0.35, 1.4, 0.25]),
    "front_plate": ([-1.2, -1.0, 0], [1.2, 1.0, 0.12]),
    "fuel_tank": ([-0.5, 0, -0.4], [0.5, 0.9, 0.4]),
    "ammo_bin": ([-0.5, 0, -0.4], [0.5, 0.9, 0.4]),
    "breaker_saw": ([-0.3, -0.9, -0.4], [0.3, 0, 0.9]),
    "parting_torch": ([-0.25, -0.6, -0.25], [0.25, 0, 0.7]),
    "survey_dish": ([-0.6, 0, -0.6], [0.6, 1.6, 0.6]),
    "strider_hips_left": ([0, 2.5, -0.8], [1.0, 3.4, 0.8]),
    "strider_hips_right": ([-1.0, 2.5, -0.8], [0, 3.4, 0.8]),
    "yard_torso_left": ([0.6, 0, -1.3], [1.5, 2.6, 1.3]),
    "yard_torso_middle": ([-0.6, 0, -1.3], [0.6, 2.6, 1.3]),
    "yard_torso_right": ([-1.5, 0, -1.3], [-0.6, 2.6, 1.3]),
    "strider_leg_stump": ([-0.37, -1.45, -1.1], [0.37, 0.36, 0.36]),
}
# Each part's origin, how it stands, and its lowest and highest corner, worked out from the dimensions above.
PARTS = {
    "strider_hips": ("ground under the pelvis", "ring up +Y, guard +Z", [-1.0, 2.5, -0.8], [1.0, 3.4, 0.8], strider_hips),
    "strider_leg": ("hip joint", "foot down -Y, toes +Z; serves either side", [-0.48, -2.75, -1.2], [0.48, 0.36, 1.2], strider_leg),
    "yard_torso": ("bottom centre", "cab +Z, bays -Z", [-1.5, 0, -1.3], [1.5, 2.6, 1.3], yard_torso),
    "cell_pack": ("bottom centre", "terminals up +Y", [-0.6, 0, -0.5], [0.6, 1.0, 0.5], cell_pack),
    "lift_upper_arm": ("shoulder", "elbow down -Y, piston -Z; serves either side", [-0.4, -1.33, -0.42], [0.4, 0, 0.35], lift_upper_arm),
    "lift_forearm": ("elbow", "jaws down -Y; serves either side", [-0.34, -0.92, -0.25], [0.34, 0.25, 0.4], lift_forearm),
    "cutter_head": ("top of the shank", "shank up +Y, nozzle +Z", [-0.3, -0.7, -0.3], [0.3, 0, 0.6], cutter_head),
    "sensor_mast": ("bottom centre", "mast +Y, lenses +Z", [-0.35, 0, -0.23], [0.35, 1.4, 0.25], sensor_mast),
    "front_plate": ("centre of the back", "ribs +Z, up +Y", [-1.2, -1.0, 0], [1.2, 1.0, 0.12], front_plate),
    "fuel_tank": ("bottom centre", "axis +X, filler up +Y", [-0.5, 0, -0.4], [0.5, 0.9, 0.4], fuel_tank),
    "ammo_bin": ("bottom centre", "open top +Y", [-0.5, 0, -0.4], [0.5, 0.9, 0.4], ammo_bin),
    "breaker_saw": ("top of the shank", "shank up +Y, blade +Z", [-0.29, -0.8967, -0.2993], [0.24, 0, 0.8672], breaker_saw),
    "parting_torch": ("top of the shank", "shank up +Y, lance +Z", [-0.245, -0.58, -0.245], [0.245, 0, 0.6997], parting_torch),
    "survey_dish": ("bottom centre", "post up +Y, dish +Z", [-0.5542, 0, -0.575], [0.5542, 1.5812, 0.5318], survey_dish),
    "strider_hips_left": ("ground under the pelvis", "the hips' +X half, cut face -X", [0, 2.5, -0.8], [1.0, 3.4, 0.8],
                          chunk(strider_hips, ((1, 0, 0), 0))),
    "strider_hips_right": ("ground under the pelvis", "the hips' -X half, cut face +X", [-1.0, 2.5, -0.8], [0, 3.4, 0.8],
                           chunk(strider_hips, ((-1, 0, 0), 0))),
    "yard_torso_left": ("bottom centre of the torso", "the torso's +X side, cut face -X", [0.6, 0, -1.3], [1.5, 2.6, 1.3],
                        chunk(yard_torso, ((1, 0, 0), TORSO_CUT))),
    "yard_torso_middle": ("bottom centre of the torso", "the torso's middle, cut faces ±X, without what spans it", [-0.6, 0, -1.3], [0.6, 2.59, 1.3],
                          chunk(yard_torso, ((1, 0, 0), -TORSO_CUT), ((-1, 0, 0), -TORSO_CUT), drop=TORSO_SPANS)),
    "yard_torso_right": ("bottom centre of the torso", "the torso's -X side, cut face +X", [-1.5, 0, -1.3], [-0.6, 2.6, 1.3],
                         chunk(yard_torso, ((-1, 0, 0), TORSO_CUT))),
    "strider_leg_stump": ("hip joint", "the leg's hub and thigh, torn off above the knee", [-0.34, -1.4122, -0.9562], [0.34, 0.36, 0.36], strider_leg_stump),
}


def build(name):
    """Build and export one part; returns its manifest entry."""
    origin, orientation, low, high, shape = PARTS[name]
    kit.reset()
    part = Part()
    shape(part)
    pieces, subparts, vertices, triangles = [], [], 0, 0
    for surface, (points, normals, faces) in sorted(part.surfaces.items()):
        colour, metalness, roughness = SURFACES[surface]
        node = f"{name}_{surface}"
        mesh = bpy.data.meshes.new(node)
        mesh.from_pydata(points, [], faces)
        mesh.attributes.new("custom_normal", "FLOAT_VECTOR", "POINT").data.foreach_set("vector", [v for n in normals for v in n])
        if mesh.validate():
            raise ValueError(f"{node}: Blender had to mend the mesh")
        material = kit.mat(surface, linear(colour), metalness, roughness)
        material.use_backface_culling = True        # single-sided in the glb, so a face that is inside out shows
        mesh.materials.append(material)
        piece = bpy.data.objects.new(node, mesh)
        bpy.context.scene.collection.objects.link(piece)
        pieces.append((piece, node, {}))
        subparts.append({"node": node, "surface": surface, "base_color_factor": [*linear(colour), 1.0]})
        vertices += len(points)
        triangles += sum(len(f) - 2 for f in faces)
    kit.export_group(name, pieces)
    return {"file": f"{name}.glb", "origin": origin, "orientation": orientation, "verts": vertices, "tris": triangles,
            "embedded_maps": [], "subparts": subparts, "bounds_m": {"min": low, "max": high},
            "extent_m": dict(zip(("min_m", "max_m"), EXTENTS[name]))}


def main():
    kit.PARTS = PARTS       # what load_mounts checks the names in the mount file against
    if kit.MOUNTS_FILE:
        kit.MOUNTS.update(kit.load_mounts(kit.MOUNTS_FILE))
    manifest = {
        "schema_version": 4, "id": "mech-parts", "class": "mechanical-part-collection",
        "frame": "+Y up, +Z forward, +X the frame's left; metres; glTF Y-up", "cell_size": 1.0, "textured": False,
        "surfaces": "material names are Dust and Steel's surfaces; the game colours them",
        "license_record": {"status": "clean", "commercial_in_game": True, "standalone_redistributable": True,
                           "source": {"kind": "local-generation", "note": "asset-harness clean lane; modelled by script"}},
        "provenance": {"source_of_truth": "manual-import", "generator_script": "blender_mech_parts.py"},
        "parts": {}}
    for name in PARTS:
        if kit.ONLY and name not in kit.ONLY:
            continue
        manifest["parts"][name] = entry = build(name)
        print(f"built {name}: {entry['verts']} verts, {entry['tris']} tris, {(kit.OUT / entry['file']).stat().st_size} bytes")
    (kit.OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
