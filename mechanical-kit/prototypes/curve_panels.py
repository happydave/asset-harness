#!/usr/bin/env python3
"""Gives a flat panel of a part a slight curve: slices it into strips and moves them along a smooth curve.

In a Blender script, on a mesh object, before it is unwrapped and baked:

  import curve_panels
  curve_panels.curve(door, along=[(0, 0, 1)], out=(1, 0, 0), rise=0.04)

On a finished .glb, whose textures stay in place. Settings are the same names, in the file's own axes, as one
set or a list of sets applied in turn:

  blender -b --python-exit-code 1 --python curve_panels.py -- IN.glb OUT.glb SETTINGS.json

  {"along": [[0, 1, 0]], "out": [1, 0, 0], "rise": 0.04}

`curve` describes the settings.
"""
import json
import math
import struct
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Color, Matrix, Vector
from mathutils.kdtree import KDTree

SEAM = 1e-4                         # faces and corners this close are the same place on butted solids
FLAT = math.radians(0.05)           # neighbours within this angle lie in one plane
LAYOUT = 5e-4                       # a corner this near to where its neighbours' layout puts it, in textures, is on it
SHARP = math.radians(35)            # where a part does not say, an edge that turns more than this is sharp
SQUARE = math.sin(math.radians(1))


class Field:
    """Where each point goes. The panel's own solid sets its middle, width and depth. Between two slices points move
    along the straight line that the strip follows, so that what stands on a strip stays flush with it."""

    def __init__(self, points, along, out, around, rise, hold, fullness, strips, front_only):
        self.along, self.out, self.around, self.front_only = along, out, around, front_only
        self.spans = [span(points, a) for a in along]
        self.back, self.front = span(points, out) if front_only else (0, 0)
        self.height = rise * (self.spans[0][1] - self.spans[0][0])
        # from the middle to an edge, placed so that each strip turns by about the same angle
        self.at = [(2 * i / strips) ** (1 / (fullness - 1)) for i in range(strips // 2 + 1)]
        self.share = [1 - u ** fullness for u in self.at]
        self.held = self.share_at([hold]) if len(along) == 1 else 1 - hold

    def share_at(self, places):
        """The share of the height at one place across the panel, or two. A cell between slices both ways is two flat
        triangles, met on the line that points to the middle."""
        cells = []
        for u in places:
            i = next(i for i in range(1, len(self.at)) if u <= self.at[i])
            cells.append((i, (u - self.at[i - 1]) / (self.at[i] - self.at[i - 1])))
        if len(cells) == 1:
            i, t = cells[0]
            return self.share[i - 1] * (1 - t) + self.share[i] * t
        (i, t), (j, r) = cells
        inner, outer = self.share[i - 1] * self.share[j - 1], self.share[i] * self.share[j]
        side = self.share[i] * self.share[j - 1] if t > r else self.share[i - 1] * self.share[j]
        return inner * (1 - max(t, r)) + side * abs(t - r) + outer * min(t, r)

    def places(self, p):
        """How far out a point is each way: 0 in the middle, 1 and -1 at the edges and beyond."""
        return [min(1.0, max(-1.0, (2 * a.dot(p) - low - high) / (high - low))) for a, (low, high) in zip(self.along, self.spans)]

    def amount(self, p):
        k = self.share_at([abs(u) for u in self.places(p)]) - self.held
        if self.front_only:
            k *= min(1.0, max(0.0, (self.out.dot(p) - self.back) / (self.front - self.back)))
        return k * self.height

    def way(self, p):
        if not self.around:
            return self.out
        point, line = self.around
        d = p - point
        return (d - line * d.dot(line)).normalized()

    def __call__(self, p):
        p = Vector(p)
        return p + self.way(p) * self.amount(p)

    def lean(self, p, step=1e-4):
        """The turn of the panel's surface at a point."""
        way = self.way(p)
        slope = sum((a * (self.amount(p + a * step) - self.amount(p - a * step)) for a in self.along), Vector()) / (2 * step)
        return way.rotation_difference(way - slope).to_matrix()

    def slices(self):
        """The planes between the strips, as (normal, distance)."""
        for a, (low, high) in zip(self.along, self.spans):
            for u in [-u for u in self.at[1:-1]] + self.at[:-1]:
                yield a, (low + high + u * (high - low)) / 2

    def cell(self, p):
        """Which cell between the slices a point is in, one signed number each way."""
        return tuple(math.copysign(next(i for i in range(1, len(self.at)) if abs(u) <= self.at[i]), u) for u in self.places(p))

    def diagonal(self, cell):
        """The plane that cuts a cell in two, as (a point in it, its normal)."""
        ends = []
        for step in (1, 0):
            ends.append([(low + high + math.copysign(self.at[int(abs(i)) - step], i) * (high - low)) / 2 for i, (low, high) in zip(cell, self.spans)])
        a, b = self.along
        (x, y), (x2, y2) = ends
        return a * x + b * y, (a * (y2 - y) - b * (x2 - x)).normalized()


class Curved:
    """What `curve` did. `where(point)` is the place a point of the panel has moved to."""

    def __init__(self, field, **counts):
        self.height, self.where = field.height, field
        self.__dict__.update(counts)

    def __str__(self):
        return (f"height {self.height * 1000:.1f} mm, triangles {self.before} -> {self.after}, solids: {self.curved} curved, "
                f"{self.carried} carried, {self.left} left alone, {self.joined} joined")


def span(points, a):
    along = [a.dot(p) for p in points]
    return min(along), max(along)


def count(bm):
    return sum(len(f.verts) - 2 for f in bm.faces)


def solids(verts):
    """The vertices in connected groups."""
    out, seen = [], set()
    for v in verts:
        if v in seen:
            continue
        seen.add(v)
        group, todo = [], [v]
        while todo:
            w = todo.pop()
            group.append(w)
            for e in w.link_edges:
                o = e.other_vert(w)
                if o not in seen:
                    seen.add(o)
                    todo.append(o)
        out.append(group)
    return out


def middle(group):
    """The middle of a group's box."""
    return Vector([sum(span([v.co for v in group], axis)) / 2 for axis in (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1)))])


def faces_of(groups):
    return list(dict.fromkeys(f for g in groups for v in g for f in v.link_faces))


def colours_in_light(bm):
    """Copies the colours that are stored as display values into layers of light, in which a straight mix is right, and
    returns what puts them back."""
    kinds = [(kind, name) for kind in (bm.loops, bm.verts) for name in kind.layers.color.keys()]

    def copy(to_light):
        for kind, name in kinds:
            light = kind.layers.float_color.get("light of " + name) or kind.layers.float_color.new("light of " + name)
            shown = kind.layers.color[name]
            for q in [q for f in bm.faces for q in f.loops] if isinstance(kind, bmesh.types.BMLoopSeq) else bm.verts:
                a, b = (shown, light) if to_light else (light, shown)
                c = Color(q[a][:3])
                q[b] = (*(c.from_srgb_to_scene_linear() if to_light else c.from_scene_linear_to_srgb()), q[a][3])
            if not to_light:
                kind.layers.float_color.remove(light)

    copy(True)
    return lambda: copy(False)


def merge_flat(bm, groups):
    """Merges neighbouring faces that lie in one plane and share a material and one straight layout of their textures and
    colours. The largest face of each patch sets the layout, so that small steps cannot add up."""
    layers = [lambda q, uv=uv: q[uv].uv for uv in bm.loops.layers.uv.values()]
    layers += [lambda q, c=c: q[c] for c in bm.loops.layers.float_color.values()] + [lambda q, c=c: q.vert[c] for c in bm.verts.layers.float_color.values()]

    def off(loop, base):
        """How far a corner is from where the layout of `base`, three corners of a face, puts it."""
        a, b, c = base
        u, v, d = b.vert.co - a.vert.co, c.vert.co - a.vert.co, loop.vert.co - a.vert.co
        n = u.cross(v)
        r, t = d.cross(v).dot(n) / n.length_squared, u.cross(d).dot(n) / n.length_squared
        return max((abs(x + (y - x) * r + (z - x) * t - w) for layer in layers for x, y, z, w in zip(*(layer(q) for q in (a, b, c, loop)))), default=0)

    bm.normal_update()
    inner, seen = [], set()
    for first in sorted(faces_of(groups), key=lambda f: -f.calc_area()):
        if first in seen or first.calc_area() < 1e-12:
            continue
        seen.add(first)
        base = max(((first.loops[i - 1], q, first.loops[i - len(first.loops) + 1]) for i, q in enumerate(first.loops)),
                   key=lambda c: (c[0].vert.co - c[1].vert.co).cross(c[2].vert.co - c[1].vert.co).length)
        if any(off(q, base) > LAYOUT for q in first.loops):
            continue
        patch, todo = {first: None}, [first]        # not a set, whose order changes from run to run
        while todo:
            f = todo.pop()
            for e in f.edges:
                for g in e.link_faces if len(e.link_faces) == 2 else ():
                    if (g not in seen and g.material_index == first.material_index and all(off(q, base) < LAYOUT for q in g.loops)):
                        seen.add(g)
                        patch[g] = None
                        todo.append(g)
        inner += [e for e in {e: None for f in patch for e in f.edges} if len(e.link_faces) == 2 and all(f in patch for f in e.link_faces)]
    bmesh.ops.dissolve_limit(bm, angle_limit=FLAT, verts=[], edges=inner, delimit=set())

    def spare(v):
        """Whether a corner lies on the straight line between its two neighbours, in space and in each layout."""
        if len(v.link_edges) != 2:
            return False
        a, b = (e.other_vert(v) for e in v.link_edges)
        way, d = b.co - a.co, v.co - a.co
        if not way.length or d.cross(way).length / way.length > way.length * FLAT / 4:
            return False
        t = d.dot(way) / way.length_squared
        for q in v.link_loops:
            before, after = q.link_loop_prev, q.link_loop_next
            r = t if before.vert is a else 1 - t
            if any(abs(x * (1 - r) + y * r - w) > LAYOUT for layer in layers for x, y, w in zip(layer(before), layer(after), layer(q))):
                return False
        return True

    for v in [v for v in dict.fromkeys(v for f in faces_of([[w for w in g if w.is_valid] for g in groups]) for v in f.verts) if len(v.link_edges) == 2]:
        if spare(v):
            bmesh.utils.vert_collapse_edge(v, v.link_edges[0])


def turns_softly(e):
    return len(e.link_faces) == 2 and e.calc_face_angle(math.pi) < SHARP


def join_butted(bm, groups):
    """Joins closed solids that share a whole face, and takes the hidden pair out. Returns how many pairs."""
    owner = {}
    for i, g in enumerate(groups):
        faces = faces_of([g])
        if all(len(e.link_faces) == 2 for f in faces for e in f.edges):
            owner.update((f, i) for f in faces)
    faces = list(owner)
    bm.normal_update()
    tree = KDTree(len(faces))
    for i, f in enumerate(faces):
        tree.insert(f.calc_center_median(), i)
    tree.balance()
    gone, onto = {}, {}

    def end(v):
        while v in onto:
            v = onto[v]
        return v

    for i, f in enumerate(faces):
        for _, j, _ in tree.find_range(f.calc_center_median(), SEAM):
            g = faces[j]
            if j <= i or f in gone or g in gone or owner[f] == owner[g] or f.normal.dot(g.normal) > -0.999:
                continue
            nearest = {v: min(f.verts, key=lambda w: (w.co - v.co).length) for v in g.verts}
            if len(set(nearest.values())) == len(f.verts) and all((w.co - v.co).length < SEAM for v, w in nearest.items()):
                gone.update({f: None, g: None})
                for v, w in nearest.items():
                    v, w = end(v), end(w)
                    if v is not w:
                        onto[v] = w
    onto = {v: end(v) for v in onto}
    bmesh.ops.delete(bm, geom=list(gone), context="FACES_ONLY")
    bmesh.ops.weld_verts(bm, targetmap=onto)
    met = [v for v in dict.fromkeys(onto.values()) if v.is_valid]
    bmesh.ops.delete(bm, geom=[e for e in dict.fromkeys(e for v in met for e in v.link_edges) if not e.link_faces], context="EDGES")
    for v in [v for v in met if v.is_valid and not v.link_faces]:
        bm.verts.remove(v)
    met = {v for v in met if v.is_valid}
    bm.normal_update()
    # the edges that ended a solid are now inside one, so their marks no longer hold
    for e in {e for v in met for e in v.link_edges if e.other_vert(v) in met}:
        e.smooth = turns_softly(e)
    return len(gone) // 2


def stitch(bm):
    """Joins the pieces that a .glb splits a solid into along its seams and hard edges. Where several solids meet at one
    edge each keeps to itself: a face goes with the next one round the edge on the side that is inside the solid."""
    # a bevel of no width leaves triangles with two corners in one place, which show nothing and would stand apart
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if len({tuple(v.co) for v in f.verts}) < 3], context="FACES")
    bm.normal_update()
    meet = {}
    for f in bm.faces:
        for q in f.loops:
            a, b = tuple(q.vert.co), tuple(q.link_loop_next.vert.co)
            if a != b:
                meet.setdefault((min(a, b), max(a, b)), []).append((q, a < b))
    onto = {}

    def end(v):
        while v in onto:
            v = onto[v]
        return v

    def sew(q, w):
        ends = {tuple(v.co): v for v in w.edge.verts}
        for v in q.edge.verts:
            v, u = end(v), end(ends[tuple(v.co)])
            if v is not u:
                onto[v] = u

    for (a, b), found in meet.items():
        line = (Vector(b) - Vector(a)).normalized()
        side = line.orthogonal().normalized()
        up = line.cross(side)

        def turn(q, forward):
            into = q.face.normal.cross(line) * (1 if forward else -1)
            return math.atan2(into.dot(up), into.dot(side))

        turns = [(q, turn(q, forward), forward) for q, forward in found]
        pairs = sorted((((s - t) % (2 * math.pi), i, j) for i, (_, s, forward) in enumerate(turns) if forward
                        for j, (_, t, back) in enumerate(turns) if not back), key=lambda pair: pair[0] if pair[0] > 1e-3 else 2 * math.pi)
        used = set()
        for angle, i, j in pairs:
            # two faces back to back are the two sides of a card, or two solids that touch
            if i not in used and j not in used and 1e-3 < angle < 2 * math.pi - 1e-3:
                used |= {i, j}
                sew(turns[i][0], turns[j][0])
        # two that wind the same way, or one with its corners in a line, which faces no way
        if len(turns) == 2 and (turns[0][2] == turns[1][2] or not all(q.face.normal.length for q, _, _ in turns)):
            sew(turns[0][0], turns[1][0])
    bmesh.ops.weld_verts(bm, targetmap={v: end(v) for v in onto})


def from_file(me):
    """A bmesh of a mesh read from a .glb: stitched, and its stored normals, which would go stale, made into sharp and
    smooth edges."""
    normals = [n.vector.copy() for n in me.corner_normals] if me.has_custom_normals else None
    bm = bmesh.new()
    bm.from_mesh(me)
    if normals:
        stored = bm.loops.layers.float_vector.new("stored_normal")
        for loop, n in zip((loop for f in bm.faces for loop in f.loops), normals):
            loop[stored] = n
    stitch(bm)
    if normals:
        for f in bm.faces:
            f.smooth = True
        for e in bm.edges:
            at = [{loop.vert: loop[stored] for loop in f.loops if loop.vert in e.verts} for f in e.link_faces]
            e.smooth = len(at) == 2 and all((at[0][v] - at[1][v]).length < 0.02 for v in e.verts)
        bm.loops.layers.float_vector.remove(stored)
    return bm


def give(bm, obj):
    """Puts a bmesh in the object in place of its mesh, without the normals a file stored."""
    bm.to_mesh(obj.data)
    bm.free()
    if obj.data.has_custom_normals:
        with bpy.context.temp_override(object=obj, active_object=obj, selected_objects=[obj]):
            bpy.ops.mesh.customdata_custom_splitnormals_clear()


def point(name, value):
    v = Vector(value)
    if len(v) != 3 or not math.isfinite(v.length):
        raise ValueError(f"{name} must hold points of three numbers, not {value}")
    return v


def direction(name, value):
    v = Vector(value)
    if len(v) != 3 or not math.isfinite(v.length) or v.length < 1e-9:
        raise ValueError(f"{name} must be a direction of three numbers with a length, not {value}")
    return v.normalized()


def check(along, out, around, rise, hold, fullness, strips, front_only, panel):
    """The directions as vectors of length 1, and the box as its low and high corner; raises ValueError for settings that cannot be met."""
    if (out is None) == (around is None):
        raise ValueError(f"give one of out ({out}) and around ({around})")
    if len(along) not in (1, 2):
        raise ValueError(f"along must hold one or two directions, not {len(along)}")
    along = [direction("along", a) for a in along]
    if around is not None:
        if front_only:
            raise ValueError("front_only needs out, not around")
        around = point("around", around[0]), direction("around", around[1])
        if len(along) > 1 or along[0].cross(around[1]).length > SQUARE:
            raise ValueError("with around, along must be one direction, parallel to its line")
    else:
        out = direction("out", out)
        for a in along:
            if abs(a.dot(out)) > SQUARE:
                raise ValueError(f"along {tuple(a)} must be square to out {tuple(out)}")
        if len(along) > 1 and abs(along[0].dot(along[1])) > SQUARE:
            raise ValueError("the two directions of along must be square to each other")
    for name, value in (("rise", rise), ("hold", hold), ("fullness", fullness), ("strips", strips)):
        if not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be a number, not {value!r}")
    if not math.isfinite(rise) or rise == 0:
        raise ValueError(f"rise must be a number other than 0, not {rise}")
    if not 0 <= hold <= 1 or len(along) > 1 and hold not in (0, 1):
        raise ValueError(f"hold must be from 0 to 1, and one of the two when along holds two directions, not {hold}")
    if not 2 <= fullness < math.inf:
        raise ValueError(f"fullness must be 2 or more, not {fullness}")
    if strips < 2 or strips % 2:
        raise ValueError(f"strips must be an even number, not {strips}")
    if panel:
        if len(panel) != 2:
            raise ValueError(f"panel must be two corners of a box, not {panel}")
        panel = [[f(a, b) for a, b in zip(*(point("panel", corner) for corner in panel))] for f in (min, max)]
    return along, out, around, panel


def curve(obj, along, out=None, around=None, rise=0.04, hold=1, fullness=2, strips=6, front_only=False, panel=None,
          finished=False, place=Matrix()):
    """Curves the flat panel of a mesh object, in the object's own axes, and returns a `Curved`.

    along       one or two directions across the panel in which it curves
    out         the direction the panel faces; or
    around      (point, direction) of a line it runs round, as a wheel arch does
    rise        the curve's height, as a fraction of the panel's width in the first `along`; negative dents it
    hold        where the panel stays put, from 0, its middle, to 1, its edges
    fullness    2 curves evenly; more keeps the middle flatter and turns the edges over
    strips      how many strips it is sliced into in each direction
    front_only  the face moves and the back stays, as on a tank; otherwise both sides move, as on a sheet
    panel       (corner, corner) of a box: the largest solid whose middle lies in it is the panel, and the others in it
                are fixed to it. Those shorter than a strip keep their shape and lean with it; longer ones curve too.
                What is outside, such as a mounting bracket, stays where it is.
    finished    the mesh was read from a .glb: its split corners are stitched, and solids that share a face stay
                apart. A mesh with stored normals always counts as one
    place       a matrix from the object's axes to those that the settings are in
    """
    along, out, around, panel = check(along, out, around, rise, hold, fullness, strips, front_only, panel)
    strips = int(strips)
    if obj.data.shape_keys or any(m.type == "ARMATURE" for m in obj.modifiers):
        raise ValueError(f"{obj.name} has shape keys or a skin, which would no longer match")

    def inside(group):
        return not panel or all(a <= m <= b for a, m, b in zip(panel[0], middle(group), panel[1]))

    before = sum(len(p.vertices) - 2 for p in obj.data.polygons)
    finished = finished or obj.data.has_custom_normals
    if finished:
        bm = from_file(obj.data)
    else:
        bm = bmesh.new()
        bm.from_mesh(obj.data)
    bm.transform(place)
    colours_back = colours_in_light(bm)
    mark = bm.verts.layers.int.new("in_panel")
    chosen = [g for g in solids(bm.verts) if inside(g)]
    left = len(solids(bm.verts)) - len(chosen)
    if not chosen:
        bm.free()
        raise ValueError(f"no solid of {obj.name} has its middle in the panel {panel}")

    for g in chosen:
        for v in g:
            v[mark] = 1

    def regroup():
        return solids([v for v in bm.verts if v[mark]])

    merge_flat(bm, chosen)
    joined = 0 if finished else join_butted(bm, regroup())
    groups = regroup()
    # the panel is the largest solid; what is fixed to it does not widen it
    main = max(groups, key=lambda g: sum(f.calc_area() for f in faces_of([g])))
    points = [v.co for v in main]
    for a in [*along, *([out] if front_only else [])]:
        if span(points, a)[1] - span(points, a)[0] < SEAM:
            bm.free()
            raise ValueError(f"the panel of {obj.name} has no size along {tuple(a)}")
    field = Field(points, along, out, around, rise, hold, fullness, strips, front_only)

    def carried(group):
        points = [v.co for v in group]
        for a, (low, high) in zip(along, field.spans):
            start, end = span(points, a)
            if end - start > (high - low) / strips:
                return False
        return not around or arc(points, around) <= (field.spans[0][1] - field.spans[0][0]) / strips

    small = [g for g in groups if g is not main and carried(g)]
    long = [g for g in groups if g not in small]
    for g in small:
        was = middle(g)
        to, lean = field(was), field.lean(was)
        for v in g:
            v.co = to + lean @ (v.co - was)
            v[mark] = 0
    merge_flat(bm, long)
    for a, distance in field.slices():
        verts = [v for v in bm.verts if v[mark]]
        faces = faces_of([verts])
        edges = list(dict.fromkeys(e for v in verts for e in v.link_edges))
        cut = bmesh.ops.bisect_plane(bm, geom=verts + edges + faces, plane_co=a * distance, plane_no=a, dist=1e-6)
        for v in cut["geom_cut"]:
            if isinstance(v, bmesh.types.BMVert):
                v[mark] = 1
    if len(along) == 2:
        # both sides of a sheet must be split into the same triangles, or they cut through each other
        cells = {}
        for f in faces_of([[v for v in bm.verts if v[mark]]]):
            cells.setdefault(field.cell(f.calc_center_median()), []).append(f)
        for cell, faces in cells.items():
            start, normal = field.diagonal(cell)
            geom = faces + list(dict.fromkeys(e for f in faces for e in f.edges)) + list(dict.fromkeys(v for f in faces for v in f.verts))
            cut = bmesh.ops.bisect_plane(bm, geom=geom, plane_co=start, plane_no=normal, dist=1e-6)
            for v in cut["geom_cut"]:
                if isinstance(v, bmesh.types.BMVert):
                    v[mark] = 1
    verts = [v for v in bm.verts if v[mark]]
    faces = faces_of([verts])
    # settled while the panel is flat, so that no edge changes with the strength of the curve
    bm.normal_update()
    for e in {e for f in faces for e in f.edges if not all(g.smooth for g in e.link_faces)}:
        e.smooth = turns_softly(e)
    for f in faces:
        f.smooth = True
    for v in verts:
        v.co = field(v.co)
    bm.normal_update()
    bm.verts.layers.int.remove(mark)
    colours_back()
    bm.transform(place.inverted())
    done = Curved(field, before=before, after=count(bm), curved=len(long), carried=len(small), left=left, joined=joined)
    give(bm, obj)
    print(f"CURVED {obj.name}: {done}", flush=True)
    return done


def arc(points, around):
    """How far a solid reaches round the line, in metres."""
    point, line = around
    spokes = [d - line * d.dot(line) for d in (p - point for p in points)]
    first = max(spokes, key=lambda s: s.length)
    side = line.cross(first)
    turns = [math.atan2(s.dot(side), s.dot(first)) for s in spokes]
    return (max(turns) - min(turns)) * first.length


# ---- the command

NAMES = ("along", "out", "around", "rise", "hold", "fullness", "strips", "front_only", "panel", "mesh")


def turned(v):
    """A point or direction in a .glb's axes, in Blender's."""
    x, y, z = v
    return Vector((x, -z, y))


def curve_file(source, target, settings):
    source, target = Path(source), Path(target)
    if target.suffix != ".glb":
        raise ValueError(f"the output {target} must be named .glb")
    if target.resolve() == source.resolve():
        raise ValueError(f"the output {target} is the input")
    sets = settings if isinstance(settings, list) else [settings]
    for one in sets:
        unknown = [name for name in one if name not in NAMES]
        if unknown:
            raise ValueError(f"no such setting: {', '.join(unknown)}; the settings are {', '.join(NAMES)}")
        if "along" not in one:
            raise ValueError("along is missing")
    data = source.read_bytes()
    has_tangents = any("TANGENT" in p["attributes"] for m in json.loads(data[20:20 + struct.unpack("<I", data[12:16])[0]]).get("meshes", [])
                       for p in m["primitives"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source))
    meshes = {o.name: o for o in bpy.context.scene.objects if o.type == "MESH"}
    prepared = set()
    for one in sets:
        one = dict(one)
        name = one.pop("mesh", None)
        if name is None and len(meshes) != 1:
            raise ValueError(f"the file has {len(meshes)} meshes; name one with mesh: {', '.join(meshes)}")
        if name is not None and name not in meshes:
            raise ValueError(f"no mesh {name} in the file; it has {', '.join(meshes)}")
        obj = meshes[name] if name else next(iter(meshes.values()))
        one["along"] = [turned(a) for a in one["along"]]
        if one.get("out"):
            one["out"] = turned(one["out"])
        for pair in ("around", "panel"):
            if one.get(pair):
                one[pair] = tuple(turned(v) for v in one[pair])
        if obj not in prepared:
            if obj.data.users > 1:
                obj.data = obj.data.copy()
            prepared.add(obj)
        curve(obj, finished=True, place=obj.matrix_world.copy(), **one)
    bpy.ops.export_scene.gltf(filepath=str(target), export_format="GLB", export_yup=True, export_extras=True, export_cameras=True,
                              export_lights=True, export_tangents=has_tangents, export_image_format="AUTO")


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    try:
        if len(args) != 3:
            raise ValueError("give IN.glb OUT.glb SETTINGS.json after --")
        curve_file(args[0], args[1], json.loads(Path(args[2]).read_text()))
    except (ValueError, TypeError, OSError) as e:
        print(f"curve_panels: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
