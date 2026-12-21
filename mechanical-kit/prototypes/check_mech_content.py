#!/usr/bin/env python3
"""Compare the labour-frame parts with Dust and Steel's content and style.

  python3 mechanical-kit/prototypes/check_mech_content.py [DIR] [--content core.json] [--style anchor.json] [--write-mounts]

DIR holds the glbs, manifest.json and mounts.json; default parts-mech/. The game's files default to the checkout that MK_GAME names, or else to
`dust-and-steel` beside this repository's main clone. `--write-mounts` writes DIR/mounts.json from the content and checks nothing. Exit 0: every row passes; 1: a row
fails; 2: not run, because a file of the game or the set cannot be read.
"""
import collections
import json
import math
import os
import struct
import subprocess
import sys
from pathlib import Path

from check_mech_fit import COMPANY_FRAME
from name_part_roots import read_glb

HERE = Path(__file__).resolve().parent
PARTS = ("strider_hips", "strider_leg", "yard_torso", "cell_pack", "lift_upper_arm", "lift_forearm", "cutter_head", "sensor_mast", "front_plate",
         "fuel_tank", "ammo_bin", "breaker_saw", "parting_torch", "survey_dish", "strider_hips_left", "strider_hips_right", "yard_torso_left",
         "yard_torso_middle", "yard_torso_right", "strider_leg_stump")
POSITION_TOL = 1e-5     # metres: positions are stored in 32 bits
ANGLE_TOL = 0.001       # degrees
COLOUR_TOL = 1e-4       # linear
FILL = 0.85             # the share of each axis that the game's own shapes must fill
BYTES = (6_000, 91_000)
SURFACES = (2, 5)
FLUSH = 2e-4            # metres: two surfaces nearer than this, facing the same way, flicker
PAINT = "company-yellow"    # the colour of `paint` on the player's frame
CUT_MARGIN = 0.008      # metres: a chunk's caps and slabs lie within 5 mm of its cuts
SECTION_TOL = 1e-4      # metres, of a surface's section's whole length
# The torso's pieces that span it from side to side, which its middle chunk leaves out, as the game's does: the cross-beam behind the power
# bay, and the two rails the cells stand on.
TORSO_SPANS = (((-1.061, 2.269, -1.291), (1.061, 2.411, -1.129)), ((-1.061, 1.049, -1.241), (1.061, 1.101, -1.099)),
               ((-1.001, 0.959, -0.401), (1.001, 1.101, -0.279)))
STUMP_SLANT = tuple(v / math.hypot(0, 0.45, 0.89) for v in (0, 0.45, 0.89))
# Each chunk and the stump: the part it is cut from; its planes, each a unit normal toward what it keeps and the plane's offset along it;
# the boxes of its parent that it leaves out; and whether all of its own shape is its parent's. The stump's torn plates and hanging lines
# are its own.
CUTS = {
    "strider_hips_left": ("strider_hips", (((1, 0, 0), 0.0),), (), True),
    "strider_hips_right": ("strider_hips", (((-1, 0, 0), 0.0),), (), True),
    "yard_torso_left": ("yard_torso", (((1, 0, 0), 0.6),), (), True),
    "yard_torso_middle": ("yard_torso", (((1, 0, 0), -0.6), ((-1, 0, 0), -0.6)), TORSO_SPANS, True),
    "yard_torso_right": ("yard_torso", (((-1, 0, 0), 0.6),), (), True),
    "strider_leg_stump": ("strider_leg", ((STUMP_SLANT, STUMP_SLANT[1] * -0.7 + STUMP_SLANT[2] * -0.45), ((0, 1, 0), -1.6)), (), False),
}
UNREADABLE = (OSError, ValueError, LookupError, TypeError, AttributeError, struct.error)


class NotRun(Exception):
    pass


def game_folder():
    """The checkout that MK_GAME names, or the one beside the main clone, from a worktree too."""
    if named := os.environ.get("MK_GAME"):
        return Path(named)
    git = subprocess.run(["git", "-C", str(HERE), "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True)
    clone = Path(git.stdout.strip()).parent if git.returncode == 0 else HERE.parents[1]
    return clone.parent / "dust-and-steel"


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        raise NotRun(f"cannot read {path}: {e}") from e


def content_mounts(part):
    return [{k: m[k] for k in ("id", "position_m", "rotation_deg")} for m in part["mounts"]]


def mount_file(content):
    """What mounts.json holds: the mounts of each part of the set that has any."""
    by_id = {p["id"]: p for p in content["parts"]}
    return {name: content_mounts(by_id[name.replace("_", "-")]) for name in PARTS
            if by_id.get(name.replace("_", "-"), {}).get("mounts")}


def linear(colour):
    srgb = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in srgb]


def stand(v):
    """A vector of the file, where a part lies on its back, in the part's frame."""
    return (v[0], -v[2], v[1])


def quaternion(deg):
    """About X, then Y, then Z, each about fixed axes, as (x, y, z, w)."""
    q = (0.0, 0.0, 0.0, 1.0)
    for axis, d in enumerate(deg):
        half = math.radians(d) / 2
        turn = [0.0, 0.0, 0.0, math.cos(half)]
        turn[axis] = math.sin(half)
        q = product(turn, q)
    return q


def product(a, b):
    (ax, ay, az, aw), (bx, by, bz, bw) = a, b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def angle_between(a, b):
    """Degrees, from the vector part: near zero the scalar part has lost it to rounding."""
    x, y, z, w = product((-a[0], -a[1], -a[2], a[3]), b)
    return math.degrees(2 * math.atan2(math.sqrt(x * x + y * y + z * z), abs(w)))


def read_part(path):
    """The root's name, the mounts in the part's frame, each mesh's material, corners, normals and triangles, and the nodes that hold anything else.

    Corners are read as the file stores them, so a node that would move, scale or nest them is among `odd`.
    """
    gltf, rest = read_glb(path)
    data = rest[8:]

    def elements(i):
        a = gltf["accessors"][i]
        v = gltf["bufferViews"][a["bufferView"]]
        form = "<" + {5121: "B", 5123: "H", 5125: "I", 5126: "f"}[a["componentType"]] * {"SCALAR": 1, "VEC3": 3}[a["type"]]
        step = v.get("byteStride") or struct.calcsize(form)
        start = v.get("byteOffset", 0) + a.get("byteOffset", 0)
        return [struct.unpack_from(form, data, start + k * step) for k in range(a["count"])]

    roots = [gltf["nodes"][i] for scene in gltf["scenes"] for i in scene["nodes"]]
    if len(roots) != 1:
        raise ValueError(f"{len(roots)} roots")
    meshes, mounts, odd = [], {}, []

    def only(node, *allowed):
        if extra := sorted(set(node) - {"name", *allowed}):
            odd.append(f"{node.get('name')}: {', '.join(extra)}")

    only(roots[0], "children")
    for node in (gltf["nodes"][i] for i in roots[0].get("children", [])):
        if "mesh" in node:
            only(node, "mesh")
            for prim in gltf["meshes"][node["mesh"]]["primitives"]:
                index = [i for i, in elements(prim["indices"])]
                meshes.append({"material": gltf["materials"][prim["material"]],
                               "points": [stand(p) for p in elements(prim["attributes"]["POSITION"])],
                               "normals": [stand(n) for n in elements(prim["attributes"]["NORMAL"])],
                               "triangles": [tuple(index[k:k + 3]) for k in range(0, len(index), 3)]})
        elif node.get("name", "").startswith("mount:"):
            only(node, "translation", "rotation")
            if node["name"][6:] in mounts:
                odd.append(f"{node['name']}: twice")
            x, y, z, w = node.get("rotation", (0, 0, 0, 1))
            mounts[node["name"][6:]] = {"position": stand(node.get("translation", (0, 0, 0))), "rotation": (x, -z, y, w)}
        else:
            odd.append(f"{node.get('name')}: neither a mesh nor a mount")
    return {"root": roots[0].get("name"), "mounts": mounts, "meshes": meshes, "odd": odd, "bytes": Path(path).stat().st_size}


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def faults_of(mesh):
    """What is wrong with a mesh as a set of closed, outward solids with sound normals."""
    out = []
    if mesh["material"].get("doubleSided"):
        out.append("its material is double-sided")
    corner = [tuple(round(v, 5) for v in p) for p in mesh["points"]]      # the file splits a corner by its normals
    group = {}      # edges, by the piece they are in: two pieces may touch at a corner

    def find(a, b):
        e = (min(a, b), max(a, b))
        group.setdefault(e, e)
        while group[e] != e:
            group[e] = group[group[e]]
            e = group[e]
        return e

    edges, volume = collections.Counter(), collections.Counter()
    sound, against = [], []
    for t in mesh["triangles"]:
        a, b, c = (corner[i] for i in t)
        if len({a, b, c}) < 3:
            continue
        sound.append(t)
        edges.update([(a, b), (b, c), (c, a)])
        group[find(a, b)] = find(b, c)
        group[find(b, c)] = find(c, a)
        p, q, r = (mesh["points"][i] for i in t)
        normal = cross([y - x for x, y in zip(p, q)], [y - x for x, y in zip(p, r)])
        if any(dot(normal, mesh["normals"][i]) <= 0 for i in t):
            against.append([round(v, 3) for v in p])
    for t in sound:
        a, b, c = (mesh["points"][i] for i in t)
        volume[find(corner[t[0]], corner[t[1]])] += dot(a, cross(b, c)) / 6
    open_edges = sum(n != edges[b, a] for (a, b), n in edges.items())
    if flat := len(mesh["triangles"]) - len(sound):
        out.append(f"{flat} triangles have no area")
    if open_edges:
        out.append(f"{open_edges} edges lack a face on one side")
    if inside_out := sum(v <= 0 for v in volume.values()):
        out.append(f"{inside_out} of {len(volume)} pieces have no volume or are inside out")
    if against:
        out.append(f"{len(against)} triangles face against a normal, the first at {against[0]}")
    if long := sum(abs(math.sqrt(dot(n, n)) - 1) > 1e-3 for n in mesh["normals"]):
        out.append(f"{long} normals are not of unit length")
    return out


def overlap_area(a, b, drop):
    """The area that two triangles of one plane share, seen along the axis `drop`."""
    u, v = [k for k in range(3) if k != drop]
    a, b = ([(p[u], p[v]) for p in t] for t in (a, b))
    side = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    if side(*b) < 0:
        b = b[::-1]
    for p, q in zip(b, b[1:] + b[:1]):
        kept = []
        for r, s in zip(a, a[1:] + a[:1]):
            here, there = side(p, q, r), side(p, q, s)
            if here >= 0:
                kept.append(r)
            if (here >= 0) != (there >= 0):
                t = here / (here - there)
                kept.append((r[0] + (s[0] - r[0]) * t, r[1] + (s[1] - r[1]) * t))
        a = kept
        if len(a) < 3:
            return 0.0
    return abs(sum(p[0] * q[1] - p[1] * q[0] for p, q in zip(a, a[1:] + a[:1]))) / 2


def flush_faces(meshes):
    """{(surface, surface): m2} where faces of two surfaces lie in one plane, face the same way and overlap."""
    planes = []
    for k, m in enumerate(meshes):
        for t in m["triangles"]:
            a, b, c = (m["points"][i] for i in t)
            n = cross([y - x for x, y in zip(a, b)], [y - x for x, y in zip(a, c)])
            size = math.sqrt(dot(n, n))
            if size > 1e-9:
                n = [x / size for x in n]
                planes.append((dot(n, a), n, (a, b, c), k))
    planes.sort(key=lambda p: p[0])
    found = collections.Counter()
    for i, (d, n, a, k) in enumerate(planes):
        for e, m, b, j in planes[i + 1:]:
            if e - d > FLUSH:
                break
            if j != k and dot(n, m) > 0.99999:
                area = overlap_area(a, b, max(range(3), key=lambda x: abs(n[x])))
                if area > 1e-6:
                    found[tuple(sorted(meshes[x]["material"].get("name") for x in (j, k)))] += area
    return found


def section(meshes, plane, others=(), boxes=()):
    """({surface: m}, [m]): the length of the lines in which a plane meets each surface's triangles, on the kept side of the other planes
    by more than the margin, and the length that triangles lying wholly inside each box add. A triangulation of a flat face does not
    change it, so a chunk and its parent compare."""
    (n, d), out, held = plane, collections.Counter(), [0.0] * len(boxes)
    for m in meshes:
        for t in m["triangles"]:
            ps = [m["points"][i] for i in t]
            ds = [dot(n, p) - d for p in ps]
            ends = [[x + (y - x) * a / (a - b) for x, y in zip(p, q)]
                    for p, a, q, b in zip(ps, ds, ps[1:] + ps[:1], ds[1:] + ds[:1]) if (a < 0) != (b < 0)]
            if len(ends) != 2:
                continue
            for other, e in others:
                a, b = (dot(other, p) - e - CUT_MARGIN for p in ends)
                if a < 0 and b < 0:
                    break
                if (a < 0) != (b < 0):
                    ends[0 if a < 0 else 1] = [x + (y - x) * a / (a - b) for x, y in zip(*ends)]
            else:
                box = next((k for k, (low, high) in enumerate(boxes) if all(all(a <= v <= b for a, v, b in zip(low, p, high)) for p in ps)), None)
                if box is None:
                    out[m["material"].get("name")] += math.dist(*ends)
                else:
                    held[box] += math.dist(*ends)
    return out, held


def cut_row(name, part, parent):
    """The row `cut`: a chunk, away from its cuts, is its parent there, and holds all of its parent there but the boxes it leaves out."""
    whole, planes, boxes, own = CUTS[name]
    clear = lambda p: all(dot(n, p) - d > CUT_MARGIN for n, d in planes)
    cell = 2 * POSITION_TOL

    def grid(meshes):
        out = collections.defaultdict(list)
        for m in meshes:
            for p in m["points"]:
                out[m["material"].get("name"), *(math.floor(v / cell) for v in p)].append(p)
        return out

    def held(at, surface, p):
        k = [math.floor(v / cell) for v in p]
        return any(math.dist(p, q) <= POSITION_TOL for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                   for q in at.get((surface, k[0] + dx, k[1] + dy, k[2] + dz), ()))

    mine, theirs = grid(part["meshes"]), grid(parent["meshes"])
    stray, missing, excused = [], [], [0] * len(boxes)
    compared = [0, 0]
    for m in part["meshes"] if own else ():
        for p in filter(clear, m["points"]):
            compared[0] += 1
            if not held(theirs, m["material"].get("name"), p):
                stray.append(f"{m['material'].get('name')} at {[round(v, 4) for v in p]}")
    for m in parent["meshes"]:
        for p in filter(clear, m["points"]):
            box = next((k for k, (low, high) in enumerate(boxes) if all(a <= v <= b for a, v, b in zip(low, p, high))), None)
            if box is not None:
                excused[box] += 1
            else:
                compared[1] += 1
                if not held(mine, m["material"].get("name"), p):
                    missing.append(f"{m['material'].get('name')} at {[round(v, 4) for v in p]}")
    # Its sections at each cut, a margin in: a piece of its parent that crosses it with no vertex there shows only in these.
    off, length, boxed = [], 0.0, [0.0] * len(boxes)
    for k, plane in enumerate(planes):
        at = (plane[0], plane[1] + CUT_MARGIN)
        others = [q for j, q in enumerate(planes) if j != k]
        theirs_at, held_out = section(parent["meshes"], at, others, boxes)
        mine_at, _ = section(part["meshes"], at, others)
        boxed = [a + b for a, b in zip(boxed, held_out)]
        length += sum(theirs_at.values())
        for surface in sorted(set(theirs_at) | set(mine_at), key=str):
            gap = mine_at[surface] - theirs_at[surface]
            if gap < -SECTION_TOL or (own and gap > SECTION_TOL):
                off.append(f"{surface} {gap * 1000:+.2f} mm against {whole}'s at cut {k + 1}")
    value = (f"{compared[0]} of its vertices are {whole}'s, {compared[1]} of {whole}'s are its" if own else
             f"{compared[1]} of {whole}'s vertices are its") + f"; {length:.3f} m of {whole}'s sections compared"
    if boxes:
        value += f"; the boxes excused {excused} vertices and {[round(b, 3) for b in boxed]} m"
    if stray:
        value += f"; {len(stray)} not {whole}'s, the first {stray[0]}"
    if missing:
        value += f"; {len(missing)} of {whole}'s missing, the first {missing[0]}"
    if off:
        value += f"; sections differ: {', '.join(off)}"
    return ("cut", not stray and not missing and not off and compared[1] > 0 and length > 0 and (compared[0] > 0 or not own), value,
            f"beyond {CUT_MARGIN * 1000:.0f} mm of its cuts, its parent's, within {POSITION_TOL * 1000} mm and of the same surface, "
            f"and its sections there its parent's within {SECTION_TOL * 1000} mm" + ("" if own else " or longer"))


def part_rows(name, part, entry, want, style):
    """[(row, passes, value, limit)] of a part against the content's part `want` and the style."""
    ident = name.replace("_", "-")
    out = [("root", part["root"] == ident, part["root"], ident),
           ("nodes", not part["odd"], part["odd"], "meshes and mounts right under the root, with only a mount moved or turned")]
    points = [p for m in part["meshes"] for p in m["points"]]
    low, high = ([pick(p[k] for p in points) for k in range(3)] for pick in (min, max))
    least, most = want["extent_m"]["min_m"], want["extent_m"]["max_m"]
    over = max(max(a - b for a, b in zip(least, low)), max(a - b for a, b in zip(high, most)))
    stated = entry.get("extent_m")
    out.append(("extent", over <= POSITION_TOL and stated == want["extent_m"],
                f"{over * 1000:.3f} mm past it; the manifest states {stated}", f"{want['extent_m']}, +{POSITION_TOL * 1000} mm"))
    shares = [(h - l) / (b - a) for l, h, a, b in zip(low, high, least, most)]
    out.append(("fill", min(shares) >= FILL, [round(s, 3) for s in shares], f"{FILL} of each axis"))

    wrong = []
    stated = {m["id"]: m for m in content_mounts(want)}
    for m in sorted(set(stated) | set(part["mounts"])):
        if m not in stated or m not in part["mounts"]:
            wrong.append(f"{m}: " + ("not in the content" if m not in stated else "missing"))
            continue
        away = math.dist(stated[m]["position_m"], part["mounts"][m]["position"])
        turned = angle_between(quaternion(stated[m]["rotation_deg"]), part["mounts"][m]["rotation"])
        if not (away <= POSITION_TOL and turned <= ANGLE_TOL):
            wrong.append(f"{m}: {away * 1000:.3f} mm and {turned:.4f} degrees off")
    out.append(("mounts", not wrong, wrong, f"the content's {len(stated)}, within {POSITION_TOL * 1000} mm and {ANGLE_TOL} degrees"))

    names = [m["material"].get("name") for m in part["meshes"]]
    unknown = sorted({str(n) for n in names if n != "paint" and n not in style["materials"]})
    out.append(("surfaces", not unknown and len(set(names)) == len(names) and SURFACES[0] <= len(names) <= SURFACES[1], names,
                f"{SURFACES[0]} to {SURFACES[1]}, each once, from the style or paint"))
    off = []
    for m in part["meshes"]:
        surface = m["material"].get("name")
        if surface in style["materials"] or surface == "paint":
            colour = style["palette"][PAINT if surface == "paint" else style["materials"][surface]["color"]]
            factor = m["material"].get("pbrMetallicRoughness", {}).get("baseColorFactor", [1, 1, 1, 1])
            if max(abs(a - b) for a, b in zip(factor, [*linear(colour), 1])) > COLOUR_TOL:
                off.append(f"{surface}: {factor}, {colour} in the palette")
    out.append(("colour", not off, off, f"the palette's, within {COLOUR_TOL}"))
    faults = [f"{m['material'].get('name')}: {f}" for m in part["meshes"] for f in faults_of(m)]
    out.append(("solid", not faults, faults, "closed pieces that face outward"))
    flush = {" and ".join(k): f"{v * 1e4:.1f} cm2" for k, v in flush_faces(part["meshes"]).items()}
    out.append(("flush", not flush, flush, f"no two surfaces in one plane within {FLUSH * 1000} mm"))
    out.append(("size", BYTES[0] <= part["bytes"] <= BYTES[1], part["bytes"], f"{BYTES[0]} to {BYTES[1]} bytes"))
    return out


def frame_of(node):
    """A frame of the content as (part, {mount: the same}), the form of COMPANY_FRAME."""
    return (node["part"].replace("-", "_"), {mount: frame_of(child) for mount, child in node["mounted"].items()})


def check(folder, content, style, frame=COMPANY_FRAME):
    """[(part, row, passes, value, limit)] of the set."""
    by_id = {p["id"]: p for p in content["parts"]}
    entries = read_json(folder / "manifest.json")["parts"]
    out = []
    for name in PARTS:
        path, ident = folder / f"{name}.glb", name.replace("_", "-")
        if not path.exists() or ident not in by_id:
            out.append((name, "present", False, "no such file" if ident in by_id else "not in the content", "a glb, and a part of the content"))
            continue
        try:
            part = read_part(path)
            out += [(name, *row) for row in part_rows(name, part, entries.get(name, {}), by_id[ident], style)]
        except UNREADABLE as e:
            out.append((name, "present", False, f"cannot be read: {e!r}", "a readable glb"))
            continue
        if name in CUTS:
            try:
                parent = read_part(folder / f"{CUTS[name][0]}.glb")
            except UNREADABLE as e:
                out.append((name, "cut", False, f"its parent {CUTS[name][0]} cannot be read: {e!r}", "a readable parent"))
            else:
                out.append((name, *cut_row(name, part, parent)))
    held = read_json(folder / "mounts.json")
    out.append(("set", "mounts.json", held == mount_file(content), "the content's mounts" if held == mount_file(content) else "not the content's mounts",
                "what --write-mounts writes"))
    company = [frame_of(f["root"]) for f in content["frames"] if f["id"] == "company-labour-frame"]
    out.append(("set", "assembly", company == [frame], "the content's" if company == [frame] else company, "the frame that check_mech_fit.py puts together"))
    return out


def commit_of(path):
    """The commit of the checkout that holds a file, and whether the file differs from it."""
    git = lambda *args: subprocess.run(["git", "-C", str(path.parent), *args], capture_output=True, text=True).stdout.strip()
    return (git("log", "-1", "--format=%h") or "unknown") + (f" with {path.name} changed since" if git("status", "--porcelain", "--", path.name) else "")


def main(argv):
    options = {}
    for flag in ("--content", "--style"):
        if flag in argv:
            at = argv.index(flag)
            if at + 1 == len(argv):
                print(f"NOT RUN: {flag} needs a file")
                return 2
            options[flag], argv = Path(argv[at + 1]), argv[:at] + argv[at + 2:]
    write = "--write-mounts" in argv
    argv = [a for a in argv if a != "--write-mounts"]
    folder = Path(argv[0]) if argv else HERE.parent / "parts-mech"
    source = options.get("--content", game_folder() / "content" / "core.json")
    try:
        content = read_json(source)
        if write:
            (folder / "mounts.json").write_text(json.dumps(mount_file(content), indent=2) + "\n")
            print(f"wrote {folder / 'mounts.json'}")
            return 0
        look = options.get("--style", game_folder() / "content" / "style" / "anchor.json")
        checked = check(folder, content, read_json(look))
        against = f"content {content['version']}, commit {commit_of(source)}, and style, commit {commit_of(look)}"
    except (NotRun, *UNREADABLE) as e:
        print(f"NOT RUN: {e if isinstance(e, NotRun) else repr(e)}")
        return 2
    failed = [r for r in checked if not r[2]]
    for part, row, _, value, limit in failed:
        print(f"FAIL {part} {row}: {value}, limit {limit}")
    print(f"{len(PARTS)} parts against {against}: {len(checked)} rows, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
