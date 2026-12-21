#!/usr/bin/env python3
"""The labour-frame parts' checks: check_mech_content.py, check_mech_fit.py, compare_parts.py --mech, and check_parts.py on this set.

  python3 mechanical-kit/prototypes/test_mech_parts.py [--game DIR]

DIR is a checkout of Dust and Steel, whose content and style the set is tested against; default the one that MK_GAME names, or else
`dust-and-steel` beside this repository's main clone.
Needs what test_part_nodes.py needs, and those two files (exit 2 without them). Faults go into copies, never into parts-mech/.
"""
import ast
import copy
import functools
import http.server
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import check_mech_content as content_check
import check_mech_fit as fit_check
import compare_parts
from test_check_parts import cubes, rewrite
from test_part_nodes import GATE, HERE, browser, check, results

MECH = HERE.parent / "parts-mech"
MOUNT = "mount:elbow"
ROWS = ("files", "root", "nodes", "bounds", "pieces", "texture", "colour", "present", "extent", "fill", "mounts", "surfaces", "solid", "flush", "size", "mounts.json",
        "assembly", "depth", "open joint", "joint", r"gap at \S+ m", "cut", "grip")
FAILED = re.compile(rf"FAIL (.+?) ({'|'.join(ROWS)}): ")


def run(script, *args, **env):
    """Returns (exit code, {(where, row)} failed, output)."""
    p = subprocess.run([sys.executable, str(HERE / script), *map(str, args)], capture_output=True, text=True, timeout=900,
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **env})
    failed = {m.groups() for m in map(FAILED.match, p.stdout.splitlines()) if m}
    return p.returncode, failed, p.stdout + p.stderr


# ---- edits to a glb, each `change(gltf, data)` for `rewrite` ------------------
def mesh_of(gltf, surface):
    """The primitive whose material is `surface`."""
    return next(p for m in gltf["meshes"] for p in m["primitives"] if gltf["materials"][p["material"]]["name"] == surface)


def place(gltf, accessor):
    a = gltf["accessors"][accessor]
    return a, gltf["bufferViews"][a["bufferView"]].get("byteOffset", 0) + a.get("byteOffset", 0)


def positions(edit, surface=None):
    """Puts `edit(x, y, z)`, in the part's frame, in place of each corner."""
    def change(gltf, data):
        for mesh in gltf["meshes"]:
            for prim in mesh["primitives"]:
                if surface in (None, gltf["materials"][prim["material"]]["name"]):
                    a, start = place(gltf, prim["attributes"]["POSITION"])
                    for k in range(a["count"]):
                        x, y, z = edit(*content_check.stand(struct.unpack_from("<3f", data, start + 12 * k)))
                        struct.pack_into("<3f", data, start + 12 * k, x, z, -y)
    return change


def triangles(surface, edit):
    """Edits the list of triangles of one surface in place; it may get shorter."""
    def change(gltf, data):
        a, start = place(gltf, mesh_of(gltf, surface)["indices"])
        letter = {5123: "H", 5125: "I"}[a["componentType"]]
        flat = struct.unpack_from(f"<{a['count']}{letter}", data, start)
        kept = [v for t in edit([list(flat[k:k + 3]) for k in range(0, len(flat), 3)]) for v in t]
        struct.pack_into(f"<{len(kept)}{letter}", data, start, *kept)
        a["count"] = len(kept)
    return change


def node(name, edit):
    def change(gltf, _):
        edit(next(n for n in gltf["nodes"] if n["name"] == name))
    return change


def material(surface, edit):
    def change(gltf, _):
        edit(next(m for m in gltf["materials"] if m["name"] == surface))
    return change


def moved(mm, axis=0):
    def edit(n):
        n["translation"][axis] += mm / 1000
    return edit


def turned(deg):
    def edit(n):
        x, y, z, w = n.get("rotation", [0, 0, 0, 1])
        half = math.radians(deg) / 2
        n["rotation"] = list(content_check.product((x, y, z, w), (math.sin(half), 0, 0, math.cos(half))))
    return edit


def drop_mount(gltf, _):
    gone = next(i for i, n in enumerate(gltf["nodes"]) if n["name"] == MOUNT)
    for n in gltf["nodes"]:
        if gone in n.get("children", []):
            n["children"].remove(gone)


def extra_mount(gltf, _):
    root = gltf["nodes"][gltf["scenes"][0]["nodes"][0]]
    root["children"].append(len(gltf["nodes"]))
    gltf["nodes"].append({"name": "mount:spare", "translation": [0, 0, 0]})


def root_mesh(gltf, _):
    """A second look at the first mesh, held by the root itself."""
    gltf["nodes"][gltf["scenes"][0]["nodes"][0]]["mesh"] = 0


def under(parent):
    """A copy of the first mesh's node under the node `parent`."""
    def change(gltf, _):
        next(n for n in gltf["nodes"] if n["name"] == parent)["children"] = [len(gltf["nodes"])]
        gltf["nodes"].append({"name": "nested", "mesh": 0})
    return change


def empty_node(gltf, _):
    gltf["nodes"][gltf["scenes"][0]["nodes"][0]]["children"].append(len(gltf["nodes"]))
    gltf["nodes"].append({"name": "spare"})


def second_mount(gltf, _):
    """The mount a second time, ahead of the right one and 0.1 m from it."""
    right = next(n for n in gltf["nodes"] if n["name"] == MOUNT)
    root = gltf["nodes"][gltf["scenes"][0]["nodes"][0]]
    root["children"].insert(0, len(gltf["nodes"]))
    gltf["nodes"].append({**right, "translation": [right["translation"][0] + 0.1, *right["translation"][1:]]})


def sixth_surface(gltf, data):
    """Two more meshes, copies of the first under other surfaces' names, shrunk inside it so that no face is flush."""
    first = gltf["meshes"][0]["primitives"][0]
    root = gltf["nodes"][gltf["scenes"][0]["nodes"][0]]
    held = {m["name"] for m in gltf["materials"]}
    colours = {s["surface"]: s["base_color_factor"] for p in json.loads((MECH / "manifest.json").read_text())["parts"].values() for s in p["subparts"]}
    for surface in sorted(set(colours) - held)[:6 - len(held)]:
        share = 0.9 - 0.01 * len(gltf["materials"])
        a, start = place(gltf, first["attributes"]["POSITION"])
        points = [struct.unpack_from("<3f", data, start + 12 * k) for k in range(a["count"])]
        middle = [(min(p[k] for p in points) + max(p[k] for p in points)) / 2 for k in range(3)]
        raw = struct.pack(f"<{3 * len(points)}f", *(m + (v - m) * share for p in points for v, m in zip(p, middle)))
        data += b"\0" * (-len(data) % 4)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(raw)})
        data += raw
        gltf["accessors"].append({**a, "bufferView": len(gltf["bufferViews"]) - 1, "byteOffset": 0})
        gltf["materials"].append({"name": surface, "pbrMetallicRoughness": {"baseColorFactor": colours[surface]}})
        gltf["meshes"].append({"primitives": [{**first, "attributes": {**first["attributes"], "POSITION": len(gltf["accessors"]) - 1},
                                               "material": len(gltf["materials"]) - 1}]})
        root["children"].append(len(gltf["nodes"]))
        gltf["nodes"].append({"name": f"extra_{surface}", "mesh": len(gltf["meshes"]) - 1})


def flush_sheet(short):
    """Brings the front face of the plate out to `short` metres behind the face of the ribs on it."""
    return positions(lambda x, y, z: (x, y, 0.12 - short if abs(z - 0.07) < 1e-4 else z), "paint")


def set_json(folder, name, edit):
    data = json.loads((folder / name).read_text())
    edit(data)
    (folder / name).write_text(json.dumps(data))


# ---- the content check ----------------------------------------------------------
def test_content(tmp, content, style):
    code, _, log = run("check_mech_content.py")
    check("content: the set passes, exit 0", code == 0 and f": {112 + 96} rows, 0 failed" in log, log[-1500:])
    named = r"commit [0-9a-f]{7,}( with \S+ changed since)?"
    check("content: it names the content's version and commit", re.search(rf"against content {re.escape(content['version'])}, {named}, and style, {named}:", log), log[-300:])

    part = lambda name: content_check.read_part(MECH / f"{name}.glb")
    entries = json.loads((MECH / "manifest.json").read_text())["parts"]
    by_id = {p["id"]: p for p in content["parts"]}

    def case(label, name, want, change=None, entry=None, against=None, held=None):
        """A copy of the part with a change, to its file or to what is read from it, fails the rows `want` alone."""
        path = tmp / f"{name}.glb"
        shutil.copy(MECH / path.name, path)
        if change:
            rewrite(path, change)
        wanted = copy.deepcopy(by_id[name.replace("_", "-")])
        if against:
            against(wanted)
        stated = copy.deepcopy(entries[name])
        if entry:
            entry(stated)
        read = content_check.read_part(path)
        if held:
            held(read)
        seen = {row for row, ok, *_ in content_check.part_rows(name, read, stated, wanted, style) if not ok}
        check(f"content: {label}", seen == set(want), str(seen))

    check("content: every part reads its mounts", {n: sorted(part(n)["mounts"]) for n in ("strider_hips", "lift_forearm", "fuel_tank")}
          == {"strider_hips": ["hip", "left-leg", "right-leg"], "lift_forearm": ["wrist"], "fuel_tank": []})
    case("a part as shipped passes", "lift_upper_arm", [])
    past = lambda by: positions(lambda x, y, z: (x, y - by if y < 0.001 else y, z), "steel")
    case("a corner 0.02 mm past the extent", "fuel_tank", ["extent"], past(2e-5))
    case("a corner 0.005 mm past it passes", "fuel_tank", [], past(5e-6))
    case("an extent in the manifest 1 mm off", "fuel_tank", ["extent"], entry=lambda e: e["extent_m"]["max_m"].__setitem__(1, 0.901))

    def taller(share):
        def edit(p):
            p["extent_m"]["max_m"][1] = 0.9 / share
        return edit
    stretch = lambda share: lambda e: e["extent_m"]["max_m"].__setitem__(1, 0.9 / share)
    case("84% of an axis filled", "fuel_tank", ["fill"], entry=stretch(0.84), against=taller(0.84))
    case("86% of an axis filled passes", "fuel_tank", [], entry=stretch(0.86), against=taller(0.86))
    case("a mount moved 0.02 mm", "lift_upper_arm", ["mounts"], node(MOUNT, moved(0.02)))
    case("a mount moved 0.005 mm passes", "lift_upper_arm", [], node(MOUNT, moved(0.005)))
    case("a mount turned 0.002 degrees", "lift_forearm", ["mounts"], node("mount:wrist", turned(0.002)))
    case("a mount turned 0.0005 degrees passes", "lift_forearm", [], node("mount:wrist", turned(0.0005)))
    case("a mount missing", "lift_upper_arm", ["mounts"], drop_mount)
    case("a mount too many", "lift_upper_arm", ["mounts"], extra_mount)
    case("a mesh moved by its node", "fuel_tank", ["nodes"], node("fuel_tank_copper", lambda n: n.update(translation=[0, 0, 0.2])))
    case("a mesh scaled by its node", "fuel_tank", ["nodes"], node("fuel_tank_copper", lambda n: n.update(scale=[1, 1, 1.1])))
    case("a mesh on the root", "fuel_tank", ["nodes"], root_mesh)
    case("a root that is scaled", "fuel_tank", ["nodes"], node("fuel-tank", lambda n: n.update(scale=[1, 1, 1.1])))
    case("a mesh under a mesh", "fuel_tank", ["nodes"], under("fuel_tank_copper"))
    case("a mesh under a mount", "lift_upper_arm", ["nodes"], under(MOUNT))
    case("a mount that is scaled", "lift_upper_arm", ["nodes"], node(MOUNT, lambda n: n.update(scale=[0.9] * 3)))
    case("a mount that is there twice", "lift_upper_arm", ["nodes"], second_mount)
    case("a node that is neither mesh nor mount", "fuel_tank", ["nodes"], empty_node)
    case("a material of another name", "fuel_tank", ["surfaces"], material("steel", lambda m: m.update(name="chrome")))
    case("a sixth surface", "lift_forearm", ["surfaces"], sixth_surface)

    def one_mesh(read):
        """All of a part's faces under its first surface."""
        first, *others = read["meshes"]
        for m in others:
            base = len(first["points"])
            first["points"] += m["points"]
            first["normals"] += m["normals"]
            first["triangles"] += [tuple(base + i for i in t) for t in m["triangles"]]
        read["meshes"] = [first]
    case("a single surface", "fuel_tank", ["surfaces"], held=one_mesh)

    def same_name(read):
        read["meshes"][1]["material"] = read["meshes"][0]["material"]
    case("one surface in two meshes", "fuel_tank", ["surfaces"], held=same_name)
    tint = lambda by: lambda m: m["pbrMetallicRoughness"]["baseColorFactor"].__setitem__(0, m["pbrMetallicRoughness"]["baseColorFactor"][0] + by)
    case("a colour off by 2e-4", "fuel_tank", ["colour"], material("paint", tint(2e-4)))
    case("a colour off by 5e-5 passes", "fuel_tank", [], material("paint", tint(5e-5)))
    case("a triangle the wrong way round", "fuel_tank", ["solid"], triangles("paint", lambda ts: [ts[0][::-1], *ts[1:]]))
    case("a triangle missing", "fuel_tank", ["solid"], triangles("paint", lambda ts: ts[1:]))
    case("a double-sided material", "fuel_tank", ["solid"], material("paint", lambda m: m.update(doubleSided=True)))

    def inside_out(gltf, data):
        """Every face and normal of one surface turned, which its edges alone do not show."""
        triangles("polymer", lambda ts: [t[::-1] for t in ts])(gltf, data)
        a, start = place(gltf, mesh_of(gltf, "polymer")["attributes"]["NORMAL"])
        struct.pack_into(f"<{3 * a['count']}f", data, start, *(-v for v in struct.unpack_from(f"<{3 * a['count']}f", data, start)))
    case("a surface inside out, its normals too", "fuel_tank", ["solid"], inside_out)

    def long_normals(gltf, data):
        a, start = place(gltf, mesh_of(gltf, "paint")["attributes"]["NORMAL"])
        struct.pack_into("<3f", data, start, *(1.01 * v for v in struct.unpack_from("<3f", data, start)))
    case("a normal 1% too long", "fuel_tank", ["solid"], long_normals)

    def away(read):
        read["meshes"][0]["normals"][0] = tuple(-v for v in read["meshes"][0]["normals"][0])
    case("a normal away from its face", "fuel_tank", ["solid"], held=away)
    case("a triangle without area", "fuel_tank", ["solid"], held=lambda read: read["meshes"][0]["triangles"].append((0, 0, 1)))

    def two_cubes(second, inverted):
        """What is wrong with a cube, and a smaller one put at `second`, as faults_of says."""
        mesh = {"material": {}, "points": [], "normals": [], "triangles": []}
        for low, size, turned in (((0, 0, 0), 1.0, False), (second, 0.5, inverted)):
            for axis, side in ((a, s) for a in range(3) for s in (0, 1)):
                u, v = (axis + 1) % 3, (axis + 2) % 3
                square = [(0, 0), (1, 0), (1, 1), (0, 1)] if (side == 1) != turned else [(0, 0), (0, 1), (1, 1), (1, 0)]
                base = len(mesh["points"])
                for at_u, at_v in square:
                    mesh["points"].append(tuple(low[k] + size * {axis: side, u: at_u, v: at_v}[k] for k in range(3)))
                    mesh["normals"].append(tuple((1.0 if (side == 1) != turned else -1.0) if k == axis else 0.0 for k in range(3)))
                mesh["triangles"] += [(base, base + 1, base + 2), (base, base + 2, base + 3)]
        return content_check.faults_of(mesh)
    check("content: two cubes that touch at a corner pass", two_cubes((1, 1, 1), False) == [], str(two_cubes((1, 1, 1), False)))
    found = two_cubes((1, 1, 1), True)
    check("content: a cube inside out that touches another at a corner", found == ["1 of 2 pieces have no volume or are inside out"], str(found))
    case("two surfaces flush", "front_plate", ["flush"], flush_sheet(0))
    case("two surfaces 0.1 mm apart", "front_plate", ["flush"], flush_sheet(1e-4))
    case("two surfaces 0.3 mm apart pass", "front_plate", [], flush_sheet(3e-4))

    shutil.copy(MECH / "fuel_tank.glb", tmp / "plain.glb")
    rewrite(tmp / "plain.glb", lambda gltf, data: None)

    def pad(to):
        def change(gltf, data):
            data += b"\0" * (to - (tmp / "plain.glb").stat().st_size)
        return change
    case("a file over 91,000 bytes", "fuel_tank", ["size"], pad(91_100))
    case("a file under 91,000 bytes passes", "fuel_tank", [], pad(90_800))
    case("a file of 5,999 bytes", "fuel_tank", ["size"], held=lambda read: read.update(bytes=5_999))
    case("a file of 6,000 bytes passes", "fuel_tank", [], held=lambda read: read.update(bytes=6_000))

    # The tools, the chunks and the stump: the parts' rows on one of them each, and the row `cut`.
    for name in sorted(content_check.CUTS.keys() | {"breaker_saw", "parting_torch", "survey_dish"}):
        case(f"{name} as shipped passes", name, [])
    above = lambda by: positions(lambda x, y, z: (x, y + by if y > -0.001 else y, z), "steel")
    case("the saw's shank 0.02 mm past the top of its extent", "breaker_saw", ["extent"], above(2e-5))
    case("the saw's shank 0.005 mm past it passes", "breaker_saw", [], above(5e-6))
    top = max(p[1] for m in part("survey_dish")["meshes"] for p in m["points"])
    reach = lambda share: lambda e: e["extent_m"]["max_m"].__setitem__(1, top / share)
    case("the dish filling 84% of its height", "survey_dish", ["fill"], entry=reach(0.84), against=reach(0.84))
    case("the dish filling 86% of its height passes", "survey_dish", [], entry=reach(0.86), against=reach(0.86))
    case("a torso chunk with a triangle missing", "yard_torso_left", ["solid"], triangles("steel", lambda ts: ts[1:]))
    case("the stump with a sixth surface", "strider_leg_stump", ["surfaces"], sixth_surface)
    back = lambda by: positions(lambda x, y, z: (x, y, z - by if 0.295 < z < 0.31 else z), "ceramic")
    case("the torch's gauge faces flush with their rims", "parting_torch", ["flush"], back(0.003))
    case("the torch's gauge faces 0.3 mm in front of their rims pass", "parting_torch", [], back(0.0027))
    shutil.copy(MECH / "parting_torch.glb", tmp / "plain_torch.glb")
    rewrite(tmp / "plain_torch.glb", lambda gltf, data: None)

    def torch_pad(to):
        def change(gltf, data):
            data += b"\0" * (to - (tmp / "plain_torch.glb").stat().st_size)
        return change
    case("the torch over 91,000 bytes", "parting_torch", ["size"], torch_pad(91_100))
    case("the torch under 91,000 bytes passes", "parting_torch", [], torch_pad(90_800))

    def cut_case(label, name, passes, mine=None, theirs=None, line=None, words=""):
        """The row `cut` of a chunk, with a change to what is read of it or of its parent, or to its line of CUTS; a row that fails says
        `words`, which name the clause."""
        read, parent, held = part(name), part(content_check.CUTS[name][0]), content_check.CUTS[name]
        for edit, of in ((mine, read), (theirs, parent)):
            if edit:
                edit(of)
        if line:
            content_check.CUTS[name] = line(held)
        try:
            row, ok, value, _ = content_check.cut_row(name, read, parent)
        finally:
            content_check.CUTS[name] = held
        check(f"content: cut: {label}", row == "cut" and ok == passes and words in value, value[:500])

    def nudge(where, by=0.001):
        """Moves the first corner that `where` picks along y."""
        def edit(read):
            m, k = next((m, k) for m in read["meshes"] for k, p in enumerate(m["points"]) if where(p))
            m["points"][k] = (m["points"][k][0], m["points"][k][1] + by, m["points"][k][2])
        return edit

    def sheet_more(read):
        """A steel triangle from a corner of the chunk that is its parent's back to its cut face, with no new corner beyond the margin."""
        m = next(m for m in read["meshes"] if m["material"].get("name") == "steel")
        k = next(k for k, p in enumerate(m["points"]) if p[0] > 0.7)
        x, y, z = m["points"][k]
        m["points"] += [(0.602, y, z), (0.602, y + 0.05, z)]
        m["normals"] += [(0, 0, 1)] * 2
        m["triangles"].append((k, len(m["points"]) - 2, len(m["points"]) - 1))

    def without(surface, where):
        """Leaves out the corners of one surface that `where` picks, and every triangle that uses one."""
        def edit(read):
            m = next(m for m in read["meshes"] if m["material"].get("name") == surface)
            kept = [k for k, p in enumerate(m["points"]) if not where(p)]
            new = {k: i for i, k in enumerate(kept)}
            m["triangles"] = [tuple(new[i] for i in t) for t in m["triangles"] if all(i in new for i in t)]
            m["points"], m["normals"] = [m["points"][k] for k in kept], [m["normals"][k] for k in kept]
        return edit

    def box_more(read, low=(-0.05, 1.2, 0.0), high=(0.05, 1.3, 0.1)):
        """A steel box, by default in the middle of the chunk, which its parent does not have."""
        corners = [(x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        read["meshes"].append({"material": {"name": "steel"}, "points": corners, "normals": [(0, 1, 0)] * 8,
                               "triangles": [t for a, b, c, d in faces for t in ((a, b, c), (a, c, d))]})

    def bolt_on_beam(read):
        """A bolt on the parent's rear cross-beam, inside the spans' first box."""
        box_more(read, (-0.05, 2.3, -1.25), (0.05, 2.38, -1.17))

    # The check keeps its own table of the cuts; it must name the planes and boxes the build cuts at.
    built = {t.id: ast.literal_eval(n.value) for n in ast.parse((HERE / "blender_mech_parts.py").read_text()).body
             if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name) and t.id in ("TORSO_SPANS", "TORSO_CUT", "STUMP_SLANT", "STUMP_FLOOR")}
    slant, point = built["STUMP_SLANT"]
    normal = tuple(v / math.hypot(*slant) for v in slant)
    at = built["TORSO_CUT"]
    want = {"strider_hips_left": [((1, 0, 0), 0)], "strider_hips_right": [((-1, 0, 0), 0)], "yard_torso_left": [((1, 0, 0), at)],
            "yard_torso_right": [((-1, 0, 0), at)], "yard_torso_middle": [((1, 0, 0), -at), ((-1, 0, 0), -at)],
            "strider_leg_stump": [(normal, sum(a * b for a, b in zip(normal, point))), ((0, 1, 0), built["STUMP_FLOOR"])]}
    same = lambda a, b: len(a) == len(b) and all(math.dist(n, m) < 1e-12 and abs(d - e) < 1e-12 for (n, d), (m, e) in zip(a, b))
    check("content: cut: the check's planes are those the build cuts at", all(same(content_check.CUTS[k][1], v) for k, v in want.items())
          and set(want) == set(content_check.CUTS), str({k: content_check.CUTS[k][1] for k in content_check.CUTS}))
    check("content: cut: the check's spans' boxes are the build's", content_check.TORSO_SPANS == built["TORSO_SPANS"]
          and content_check.CUTS["yard_torso_middle"][2] == built["TORSO_SPANS"], str(built["TORSO_SPANS"]))
    for name in content_check.CUTS:
        cut_case(f"{name} as shipped passes", name, True)
    cut_case("a corner of a torso chunk 1 mm off its parent's, beyond the margin", "yard_torso_left", False, mine=nudge(lambda p: p[0] > 0.7),
             words="not yard_torso's")
    cut_case("a corner of a torso chunk's cut face moved 1 mm passes", "yard_torso_left", True,
             mine=nudge(lambda p: abs(p[0] - 0.6) < 1e-6))
    # The alloy cap's corner at x 0.601: inside the margin, on a piece that the section 8 mm in crosses.
    within = lambda p: 0.6 + 1e-6 < p[0] < 0.608
    cut_case("a corner within the margin moved 0.5 mm, its section 0.14 mm short", "yard_torso_left", False, mine=nudge(within, 0.0005),
             words="sections differ")
    cut_case("a corner within the margin moved 0.2 mm, its section 0.05 mm short, passes", "yard_torso_left", True, mine=nudge(within, 0.0002))
    cut_case("a sheet across the section that its parent lacks, a longer section", "yard_torso_left", False, mine=sheet_more, words="sections differ")
    cut_case("a box in the middle chunk that its parent lacks", "yard_torso_middle", False, mine=box_more, words="not yard_torso's")
    cut_case("a bolt on the parent's cross-beam, in the spans' box, that the middle chunk leaves out, passes", "yard_torso_middle", True,
             theirs=bolt_on_beam)
    cut_case("the same bolt outside the spans' boxes, which the middle chunk lacks", "yard_torso_middle", False,
             theirs=lambda read: box_more(read, (-0.05, 2.0, -1.25), (0.05, 2.08, -1.17)), words="of yard_torso's missing")
    cut_case("the left hips without a piece its parent has", "strider_hips_left", False, mine=without("paint", lambda p: p[0] > 0.3),
             words="of strider_hips's missing")
    first = lambda held: (held[0], held[1], (((-1.0, 2.269, -1.291), (1.0, 2.411, -1.129)), *held[2][1:]), held[3])
    cut_case("the spans' first box too short to hold the cross-beam", "yard_torso_middle", False, line=first, words="sections differ")
    cut_case("the stump without the leg's hub", "strider_leg_stump", False,
             mine=without("alloy", lambda p: abs(p[0]) < 0.35 and math.hypot(p[1], p[2]) < 0.37), words="of strider_leg's missing")
    cut_case("a chunk measured against a plane that leaves nothing beyond the margin", "strider_hips_left", False,
             line=lambda held: (held[0], (((1, 0, 0), 1.0),), held[2], held[3]), words="0 of strider_hips's are its")

    folder = tmp / "set"

    def whole(label, want, *args, change):
        shutil.rmtree(folder, ignore_errors=True)
        shutil.copytree(MECH, folder)
        change()
        code, failed, log = run("check_mech_content.py", folder, *args)
        check(f"content: {label}", code == 1 and failed == want, f"{code} {failed}\n{log[-600:]}")

    def exchange():
        for a, b in (("fuel-tank", "ammo-bin"), ("ammo-bin", "fuel-tank")):
            rewrite(folder / f"{a.replace('-', '_')}.glb", node(a, lambda n, b=b: n.update(name=b)))
    whole("the tank's and the bin's roots exchanged", {("fuel_tank", "root"), ("ammo_bin", "root")}, change=exchange)

    def exchange_tools():
        for a, b in (("breaker-saw", "parting-torch"), ("parting-torch", "breaker-saw")):
            rewrite(folder / f"{a.replace('-', '_')}.glb", node(a, lambda n, b=b: n.update(name=b)))
    whole("the saw's and the torch's roots exchanged", {("breaker_saw", "root"), ("parting_torch", "root")}, change=exchange_tools)
    whole("a part missing", {("ammo_bin", "present")}, change=lambda: (folder / "ammo_bin.glb").unlink())
    whole("the hips missing fails their chunks' cut, not their presence", {("strider_hips", "present"), ("strider_hips_left", "cut"),
          ("strider_hips_right", "cut")}, change=lambda: (folder / "strider_hips.glb").unlink())
    whole("a file that is no glb", {("ammo_bin", "present")}, change=lambda: (folder / "ammo_bin.glb").write_bytes(b"glTF"))
    fewer = copy.deepcopy(content)
    fewer["parts"] = [p for p in fewer["parts"] if p["id"] != "fuel-tank"]
    (tmp / "fewer.json").write_text(json.dumps(fewer))
    whole("a part that the content lacks", {("fuel_tank", "present")}, "--content", tmp / "fewer.json", change=lambda: None)
    whole("a stale mounts.json", {("set", "mounts.json")},
          change=lambda: set_json(folder, "mounts.json", lambda m: m["lift_forearm"][0]["position_m"].__setitem__(1, -0.9)))
    other = copy.deepcopy(content)
    company = next(f for f in other["frames"] if f["id"] == "company-labour-frame")
    company["root"]["mounted"]["hip"]["mounted"]["tank-bay"]["part"] = "ammo-bin"
    (tmp / "other.json").write_text(json.dumps(other))
    whole("a company frame that is put together otherwise", {("set", "assembly")}, "--content", tmp / "other.json", change=lambda: None)
    for flag in ("--content", "--style"):
        code, failed, log = run("check_mech_content.py", flag, tmp / "absent.json")
        check(f"content: no file at {flag} is not run, exit 2", code == 2 and "NOT RUN" in log and not failed, log[-400:])
        code, failed, log = run("check_mech_content.py", flag)
        check(f"content: {flag} without a file is not run, exit 2", code == 2 and f"NOT RUN: {flag} needs a file" in log, log[-400:])
    (tmp / "unnumbered.json").write_text(json.dumps({k: v for k, v in content.items() if k != "version"}))
    code, failed, log = run("check_mech_content.py", "--content", tmp / "unnumbered.json")
    check("content: a content without a version is not run, exit 2", code == 2 and "NOT RUN: KeyError('version')" in log, log[-400:])

    repo = tmp / "game"
    repo.mkdir()
    git = lambda *args: subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@invalid", *args], check=True, capture_output=True)
    for name, data in (("core.json", content), ("anchor.json", style)):
        (repo / name).write_text(json.dumps(data))
    git("init")
    git("add", "core.json", "anchor.json")
    git("commit", "-m", "both")
    for name in (None, "core.json", "anchor.json"):
        if name:
            (repo / name).write_text((repo / name).read_text() + "\n")
        code, _, log = run("check_mech_content.py", "--content", repo / "core.json", "--style", repo / "anchor.json")
        seen = [bool(m) for m in re.findall(r"commit [0-9a-f]{7,}( with \S+ changed since)?", log)]
        want = {None: [False, False], "core.json": [True, False], "anchor.json": [True, True]}[name]
        check(f"content: it says whether the files differ from the commit, {name or 'neither'} changed", code == 0 and seen == want, log[-400:])
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    code, failed, log = run("check_mech_content.py", folder)
    check("content: no manifest is not run, exit 2", code == 2 and "NOT RUN" in log and not failed, log[-400:])
    code, _, log = run("check_mech_content.py", folder, "--write-mounts")
    check("content: --write-mounts gives the shipped file", code == 0 and (folder / "mounts.json").read_bytes() == (MECH / "mounts.json").read_bytes(), log)


# ---- the fit check --------------------------------------------------------------
def test_fit_rows():
    """The limits of the fit check, on made-up measurements."""
    mounts, manifest = (json.loads((MECH / f).read_text()) for f in ("mounts.json", "manifest.json"))
    shoulder = {"gap": 0.0, "gap_at": {"1.8": 0.0242, "1.68": 0.041, "1.5": 0.0663}}

    def case(label, want, mount, mounts=mounts, manifest=manifest, **values):
        pair = {"a": "yard_torso", "b": "part", "mount": mount, "gap": 0.0, "depth": 0.0, "samples": 1, "gap_at": {}, **values}
        seen = {row for _, row, ok, *_ in fit_check.rows({"mounts": {}, "pairs": {"frame": [pair]}}, mounts, manifest) if not ok}
        check(f"fit rows: {label}", seen == set(want), str(seen))

    case("a joint 1.9 mm apart passes", [], "tank-bay", gap=0.0019)
    case("a joint 2.1 mm apart", ["joint"], "tank-bay", gap=0.0021)
    case("1.9 mm inside passes", [], "tank-bay", depth=0.0019)
    case("2.1 mm inside", ["depth"], "tank-bay", depth=0.0021)
    case("2.1 mm inside a part that is not its neighbour", ["depth"], None, depth=0.0021)
    case("two parts that share no joint may be apart", [], None, gap=0.05)
    for gap, ok in ((0.0019, True), (0.0021, False)):
        case(f"a plate {gap * 1000:.1f} mm off{' passes' if ok else ''}", [] if ok else ["joint"], "front-plate", gap=gap)
    for side in ("left-arm", "right-arm"):
        case(f"{side} as the content forces it passes", [], side, **shoulder)
        case(f"{side} 2.1 mm off at the nearest", ["open joint"], side, **{**shoulder, "gap": 0.0021})
    for height, want in (("1.8", 0.0242), ("1.68", 0.041), ("1.5", 0.0663)):
        for by, ok in ((-0.0012, False), (-0.0008, True), (0.0018, True), (0.0022, False)):
            case(f"a shoulder {by * 1000:+.1f} mm at {height} m{' passes' if ok else ''}", [] if ok else [f"gap at {float(height):.2f} m"], "left-arm",
                 gap=0.0, gap_at={**shoulder["gap_at"], height: want + by})
    case("a shoulder with nothing at 1.5 m", ["gap at 1.50 m"], "left-arm", gap=0.0, gap_at={**shoulder["gap_at"], "1.5": None})
    for label, pads, gap, ok in (("one pad 1.9 mm from the tool", 1, 0.0019, True), ("one pad 2.1 mm from the tool", 1, 0.0021, False),
                                 ("no pad found", 0, 0.0, False), ("two pads found at one side", 2, 0.0, False)):
        measured = {"mounts": {}, "pairs": {}, "grip": {"arm with the saw": {"+x": {"pads": pads, "gap": gap}}}}
        seen = {row for _, row, good, *_ in fit_check.rows(measured, mounts, manifest) if not good}
        check(f"fit rows: {label}{' passes' if ok else ''}", seen == (set() if ok else {"grip"}), str(seen))

    def changed(data, edit):
        data = copy.deepcopy(data)
        edit(data)
        return data
    turn = changed(mounts, lambda m: next(x for x in m["yard_torso"] if x["id"] == "left-arm")["rotation_deg"].__setitem__(1, 1))
    wide = changed(manifest, lambda m: m["parts"]["yard_torso"]["extent_m"]["max_m"].__setitem__(2, 1.35))
    case("an arm's mount turned is out of date", ["open joint"], "left-arm", mounts=turn, **shoulder)
    case("another extent of the torso is out of date", ["open joint"], "left-arm", manifest=wide, **shoulder)
    check("fit rows: depth is measured at points 20 mm apart", fit_check.SAMPLE_M == 0.02)


def test_cut(tmp):
    """The plane cut of blender_mech_parts.py on small pieces that blender_mech_cut_cases.py makes."""
    blender = os.environ.get("MK_BLENDER") or str(Path.home() / "blender-5.2" / "blender")
    p = subprocess.run([blender, "--background", "--python-exit-code", "1", "--python", str(HERE / "blender_mech_cut_cases.py"), "--", "--out", str(tmp)],
                       capture_output=True, text=True, errors="replace", timeout=300, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    found = json.loads((tmp / "cuts.json").read_text()) if p.returncode == 0 and (tmp / "cuts.json").exists() else {}
    cube = found.get("a cube cut through its middle", {})
    # Half the cube, less the millimetre that the first surface is cut in by. Blender's vectors are 32-bit, so 1e-7 m3.
    check("cut: a cube cut through its middle is one closed piece, facing out, of the volume it keeps",
          cube.get("pieces") == 1 and cube.get("closed") is True and abs(cube.get("volume", 0) - 0.499) < 1e-7, str(cube) or (p.stdout + p.stderr)[-800:])
    # Its faces that do not look along the cut are not convex, and are cut as triangles, some on one side only. It keeps x from 0.601
    # to 1 of the arm 0.3 deep: 0.399 by 0.3 by 1.
    ell = found.get("an L-shaped prism cut through one arm", {})
    check("cut: an L-shaped prism cut through one arm is one closed piece of the volume it keeps",
          ell.get("pieces") == 1 and ell.get("closed") is True and abs(ell.get("volume", 0) - 0.1197) < 1e-7, str(ell) or (p.stdout + p.stderr)[-800:])
    # Its faces at the axis have no area, and cross the cut: they are passed over.
    lathe = found.get("a lathe that is not rounded, cut along its axis", {})
    check("cut: a lathe that is not rounded, cut along its axis, is one closed piece facing out",
          lathe.get("pieces") == 1 and lathe.get("closed") is True and lathe.get("volume", 0) > 0, str(lathe))
    slant = found.get("a slanted box cut off centre", {})
    check("cut: a slanted box cut off centre is one piece, closed to the exact point at every edge, facing out",
          slant.get("pieces") == 1 and slant.get("closed") is True and slant.get("volume", 0) > 0, str(slant))
    sliver = found.get("a cube with a corner 3e-5 m from the cut", {})
    check("cut: a cube with a corner 3e-5 m from the cut, beyond the content check's weld, is cut into one closed piece",
          sliver.get("pieces") == 1 and sliver.get("closed") is True, str(sliver))
    for label, words in (("a cube with a corner 1e-8 m from the cut", "lies within"), ("a cube with a corner 1.5e-5 m from the cut", "lies within"),
                         ("a cube with a face missing", "leaves a piece open"),
                         ("a bow-tie loft", "crosses itself"), ("a tube cut across its wall", "one loop inside another"),
                         ("two cubes that share an edge across the cut", "section branches")):
        check(f"cut: {label} raises that {words}", words in found.get(label, {}).get("raised", ""), str(found.get(label)))


def test_fit(tmp):
    test_fit_rows()
    (tmp / "cut").mkdir()
    test_cut(tmp / "cut")
    raise_by = lambda by: positions(lambda x, y, z: (x, y + by, z))
    plate_mount = lambda m: next(x for x in m["yard_torso"] if x["id"] == "front-plate")["position_m"].__setitem__(2, 1.305)
    arm_mount = lambda m: next(x for x in m["yard_torso"] if x["id"] == "left-arm")["position_m"].__setitem__(0, 1.91)
    to = lambda axis, v: lambda n: n["translation"].__setitem__(axis, v)
    both = ("company frame", "torso with bin and plate")
    at = lambda pair, row, where=both: {(f"{a}: {pair}", row) for a in where}
    arms = ("yard_torso and lift_upper_arm at left-arm", "yard_torso and lift_upper_arm at right-arm")
    plate = at("yard_torso and front_plate", "joint", both[1:])

    def short_bearing(x, y, z):
        return (math.copysign(abs(x) - 0.005, x) if abs(x) > 1.45 else x, y, z)

    def skewer(x, y, z):
        """The tank drawn out into a thin bar through both sills, with no corner inside either."""
        assert not 1.13 < abs(6 * x) < 1.27, "a corner of the tank would be inside a sill"
        return (x * 6, 0.13 + (y - 0.45) * 0.06, z * 0.06)

    def edit_mounts(edit):
        return lambda f: set_json(f, "mounts.json", lambda m: edit(m["yard_torso"]))

    cases = {
        "a bar through the sills is inside, with no corner there": (1, at("yard_torso and fuel_tank", "depth", both[:1]),
                                                                    lambda f: rewrite(f / "fuel_tank.glb", positions(skewer))),
        "a mount turned 0.002 degrees in the glb alone": (1, {("yard_torso", "mounts")}, lambda f: rewrite(f / "yard_torso.glb", node("mount:sensor", turned(0.002)))),
        "a mount that mounts.json lacks": (1, {("yard_torso", "mounts")}, edit_mounts(lambda ms: ms.pop(next(i for i, m in enumerate(ms) if m["id"] == "sensor")))),
        "a mount that the glb lacks": (1, {("yard_torso", "mounts")}, edit_mounts(lambda ms: ms.append({**ms[0], "id": "spare"}))),
        "a tank lifted 5 mm is apart": (1, at("yard_torso and fuel_tank", "joint", both[:1]), lambda f: rewrite(f / "fuel_tank.glb", raise_by(0.005))),
        "a tank sunk 5 mm is inside": (1, at("yard_torso and fuel_tank", "depth", both[:1]), lambda f: rewrite(f / "fuel_tank.glb", raise_by(-0.005))),
        "a plate 5 mm further out": (1, plate, lambda f: rewrite(f / "front_plate.glb", positions(lambda x, y, z: (x, y, z + 0.005)))),
        "a shoulder bearing 5 mm short": (1, {w for a in arms for row in ("open joint", "gap at 1.80 m", "gap at 1.68 m", "gap at 1.50 m") for w in at(a, row)},
                                          lambda f: rewrite(f / "yard_torso.glb", positions(short_bearing, "alloy"))),
        "the plate's mount moved out in the glb alone": (1, {("yard_torso", "mounts")} | plate,
                                                         lambda f: rewrite(f / "yard_torso.glb", node("mount:front-plate", to(1, 1.305)))),
        "the plate's mount moved out everywhere leaves the plate apart": (1, plate, lambda f: (
            rewrite(f / "yard_torso.glb", node("mount:front-plate", to(1, 1.305))), set_json(f, "mounts.json", plate_mount))),
        "the arm's mount moved everywhere is an expectation out of date": (1, at(arms[0], "open joint"), lambda f: (
            rewrite(f / "yard_torso.glb", node("mount:left-arm", to(0, 1.91))), set_json(f, "mounts.json", arm_mount))),
        "an extent that moved is an expectation out of date": (1, at(arms[0], "open joint") | at(arms[1], "open joint"), lambda f: set_json(
            f, "manifest.json", lambda m: m["parts"]["lift_upper_arm"]["extent_m"]["max_m"].__setitem__(2, 0.36))),
        "a part with a face missing is not run": (2, set(), lambda f: rewrite(f / "fuel_tank.glb", triangles("paint", lambda ts: ts[1:]))),
        "a part missing is not run": (2, set(), lambda f: (f / "ammo_bin.glb").unlink()),
        "no mounts.json is not run": (2, set(), lambda f: (f / "mounts.json").unlink()),
    }

    # The tools, the chunks and the stump. A tool's shank is its steel within 0.2 m of the middle and wider than 0.17 m, below its other pieces;
    # the torch's bolts on it are left where they are.
    def shank(by, wider=0.0):
        def edit(x, y, z):
            bolt = -0.23 < y < -0.09 and -0.01 < z < 0.1
            return (math.copysign(abs(x) + wider, x) + by if 0.17 < abs(x) <= 0.2005 and z < 0.15 and not bolt else x, y, z)
        return positions(edit, "steel")
    saw, torch = "arm with the saw", "arm with the torch"
    pad = lambda assembly, tool, side: (f"{assembly}: {tool} and the pad at {side}", "grip")
    gripped = lambda assembly, tool, row: (f"{assembly}: lift_forearm of lift_upper_arm and {tool}", row)
    for mm, ok in ((5, False), (1.5, True)):
        cases.update({
            f"the saw's shank {mm} mm narrower each side{' passes' if ok else ''}":
                (0 if ok else 1, set() if ok else {pad(saw, "breaker_saw", "+x"), pad(saw, "breaker_saw", "-x"), gripped(saw, "breaker_saw", "joint")},
                 lambda f, mm=mm: rewrite(f / "breaker_saw.glb", shank(0, -mm / 1000))),
            f"the saw's shank moved {mm} mm along x{' passes' if ok else ''}":
                (0 if ok else 1, set() if ok else {pad(saw, "breaker_saw", "-x"), gripped(saw, "breaker_saw", "depth")},
                 lambda f, mm=mm: rewrite(f / "breaker_saw.glb", shank(mm / 1000))),
            f"the torch's shank {mm} mm wider each side{' passes' if ok else ''}":
                (0 if ok else 1, set() if ok else {gripped(torch, "parting_torch", "depth")},
                 lambda f, mm=mm: rewrite(f / "parting_torch.glb", shank(0, mm / 1000))),
            f"the dish lifted {mm} mm{' passes' if ok else ''}":
                (0 if ok else 1, set() if ok else {("torso with the dish: yard_torso and survey_dish", "joint")},
                 lambda f, mm=mm: rewrite(f / "survey_dish.glb", raise_by(mm / 1000))),
            f"the stump moved {mm} mm onto the axle's end{' passes' if ok else ''}":
                (0 if ok else 1, set() if ok else {("hips with a stump and a leg: strider_hips and strider_leg_stump", "depth")},
                 lambda f, mm=mm: rewrite(f / "strider_leg_stump.glb", positions(lambda x, y, z: (x - mm / 1000, y, z)))),
        })

    def one(item):
        k, (label, (want_code, want, change)) = item
        folder = tmp / f"fit{k}"
        shutil.copytree(MECH, folder)
        change(folder)
        code, failed, log = run("check_mech_fit.py", folder)
        good = code == want_code and failed == want and ("NOT RUN" in log) == (want_code == 2)
        if "out of date" in label:
            good = good and log.count("expectation out of date") == len(want)
        return f"fit: {label}", good, f"{code} {failed}\n{log[-700:]}"

    code, failed, log = run("check_mech_fit.py")
    check("fit: the set passes, exit 0", code == 0 and f"{2 + 4} assemblies, {22 + 7} pairs, {65 + 22} rows, 0 failed" in log, log[-1500:])
    check("fit: the plate touches the torso", re.search(r"yard_torso and front_plate, mount front-plate: [01]\.\d\d mm apart", log), log[-3000:])
    check("fit: a shoulder's gaps, depth and points are printed", re.search(
        r"yard_torso and lift_upper_arm at left-arm, mount left-arm: \S+ mm apart, \S+ mm at 1.8 m, \S+ mm at 1.68 m, \S+ mm at 1.5 m, \S+ mm inside \(\d+ points\)", log), log[-3000:])
    code, _, log = run("check_mech_fit.py", MK_BLENDER=str(tmp / "no-blender"))
    check("fit: no Blender is not run, exit 2", code == 2 and "NOT RUN: Blender did not run" in log, log[-300:])
    other = tmp / "other-blender"
    real = os.environ.get("MK_BLENDER") or str(Path.home() / "blender-5.2" / "blender")
    other.write_text(f'#!/bin/sh\n[ "$1" = --version ] && echo "Blender 4.0.2 LTS" && exit 0\nexec "{real}" "$@"\n')
    other.chmod(0o755)
    code, _, log = run("check_mech_fit.py", MK_BLENDER=str(other))
    check("fit: another version of Blender is not run, exit 2", code == 2 and "NOT RUN: needs Blender 5.2.6" in log and "is 4.0.2" in log, log[-300:])

    bars = tmp / "bars"
    bars.mkdir()
    cubes(bars / "yard_torso.glb", ((0, 0, 0), (4, 0.1, 0.1)))
    rewrite(bars / "yard_torso.glb", lambda gltf, _: (gltf["nodes"].append({"name": "mount:cross"}), gltf["nodes"][0].update(children=[1])))
    cubes(bars / "front_plate.glb", ((0, 0, 0.101), (0.1, 4, 0.1)))
    held, fit_check.ASSEMBLIES = fit_check.ASSEMBLIES, {"bars": ("yard_torso", {"cross": ("front_plate", {})})}
    try:
        (pair,), = fit_check.measure(bars, {})["pairs"].values()
    finally:
        fit_check.ASSEMBLIES = held
    check("fit: two crossed bars, whose corners are far away, are 1 mm apart", abs(pair["gap"] - 0.001) < 1e-6 and pair["depth"] == 0, str(pair))
    with ThreadPoolExecutor(3) as pool:
        for found in pool.map(one, enumerate(cases.items())):
            check(*found)


# ---- the rebuild ----------------------------------------------------------------
def test_compare(tmp):
    code, _, log = run("compare_parts.py", "--mech", MK_MATERIALS=str(tmp / "no-maps"))
    check("compare: the set is what the script builds, without maps", code == 0 and f"{11 + 9} parts compared" in log and ", 0 differ" in log and "PINNED" not in log, log[-900:])
    code, _, log = run("compare_parts.py", "--mech", tmp / "absent")
    check("compare: --mech takes a folder", code == 2 and f"NOT RUN: no folder at {tmp / 'absent'}" in log, log[-300:])
    (tmp / "built").mkdir()
    built = compare_parts.rebuild(tmp / "built", MECH / "mounts.json")
    check("compare: the script writes the shipped manifest", (built / "manifest.json").read_bytes() == (MECH / "manifest.json").read_bytes())
    code, _, log = run("compare_parts.py", MK_MATERIALS=str(tmp / "no-maps"))
    check("compare: the rover set without maps is still not run", code == 2 and "NOT RUN: no maps" in log, log[-300:])

    def rows(change):
        folder = tmp / "compared"
        shutil.rmtree(folder, ignore_errors=True)
        shutil.copytree(MECH, folder)
        change(folder)
        return {(part, row) for part, found in compare_parts.check(folder, MECH, {}).items() for row, _ in found}

    first = []

    def nudge(x, y, z):
        first.append(1)
        return (x + (1e-6 if len(first) == 1 else 0), y, z)
    check("compare: a corner moved by 1e-6 m", ("lift_forearm", "shape") in rows(lambda f: rewrite(f / "lift_forearm.glb", positions(nudge))))
    seen = rows(lambda f: rewrite(f / "lift_forearm.glb", node("mount:wrist", moved(1))))
    check("compare: a mount moved 1 mm", seen == {("lift_forearm", "nodes")}, str(seen))
    seen = rows(lambda f: rewrite(f / "lift_forearm.glb", material("steel", lambda m: m.update(name="chrome"))))
    check("compare: a material renamed", seen == {("lift_forearm", "material")}, str(seen))
    seen = rows(lambda f: (f / "lift_forearm.glb").unlink())
    check("compare: a part missing", seen == {("lift_forearm", "files")}, str(seen))
    seen = rows(lambda f: shutil.copy(f / "lift_forearm.glb", f / "spare.glb"))
    check("compare: a part too many", seen == {("spare", "files")}, str(seen))


# ---- check_parts.py on this set -------------------------------------------------
def test_parts(tmp):
    code, _, log = run("check_parts.py", MECH)
    check("parts: the set passes, exit 0", code == 0 and f"{11 + 9} parts, {66 + 54} rows, 0 failed" in log, log[-900:])
    p = subprocess.run([sys.executable, str(HERE.parents[1] / "tools" / "validate_manifests.py")], capture_output=True, text=True, timeout=120)
    check("parts: validate_manifests.py passes the set's manifest", "ok   mechanical-kit/parts-mech/manifest.json" in p.stdout, p.stdout[-600:])
    folder = tmp / "parts"
    shutil.copytree(MECH, folder)
    rewrite(folder / "fuel_tank.glb", node("fuel-tank", lambda n: n.update(translation=[0, 0.001, 0])))
    rewrite(folder / "ammo_bin.glb", material("paint", lambda m: m["pbrMetallicRoughness"]["baseColorFactor"].__setitem__(0, 0.5)))
    cubes(folder / "cell_pack.glb", ((0, 0, 0), 0.1), ((0.5, 0, 0), 0.1))
    set_json(folder, "manifest.json", lambda m: (m["parts"]["cell_pack"].update(subparts=[], bounds_m={"min": [-0.05] * 3, "max": [0.55, 0.05, 0.05]}),
                                                 m["parts"]["sensor_mast"].pop("embedded_maps"), m["parts"]["front_plate"]["bounds_m"]["max"].__setitem__(2, 0.13)))
    code, failed, log = run("check_parts.py", folder)
    want = {("fuel_tank", "root"), ("fuel_tank", "bounds"), ("ammo_bin", "colour"), ("cell_pack", "pieces"), ("sensor_mast", "texture"), ("front_plate", "bounds")}
    check("parts: each fault fails its own rows alone", code == 1 and failed == want, f"{failed ^ want}\n{log[-900:]}")


# ---- what else reads the files --------------------------------------------------
def test_readers(tmp):
    names = [p.name for p in sorted(MECH.glob("*.glb"))]
    validator = GATE / "vendor" / "gltf_validator" / "gltf_validator"
    for name in names:
        issues = json.loads(subprocess.run([str(validator), "-o", str(MECH / name)], capture_output=True, text=True, timeout=120).stdout)["issues"]
        check(f"readers: {name}: no glTF errors or warnings", issues["numErrors"] == issues["numWarnings"] == 0, str(issues["messages"])[:300])
    root = tmp / "site"
    root.mkdir()
    shutil.copy(HERE / "load_page.html", root / "page.html")
    (root / "vendor").symlink_to(GATE / "vendor")
    for name in names:
        (root / name).symlink_to(MECH / name)
    (root / "job.json").write_text(json.dumps(names))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(browser._Quiet, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        dom = browser._run_page(browser._chromium(), f"http://127.0.0.1:{server.server_address[1]}/page.html", tmp / "profile")
    finally:
        server.shutdown()
        server.server_close()
    loaded = json.loads(browser._extract(dom, "result"))
    mounts = json.loads((MECH / "mounts.json").read_text())
    entries = json.loads((MECH / "manifest.json").read_text())["parts"]
    for name in names:
        part, got = Path(name).stem, loaded.get(name) or {"error": "no result"}
        nodes = got.get("nodes", [])
        check(f"readers: GLTFLoader loads {name} with its root and no map",
              got.get("roots") == 1 and [n["original"] for n in nodes if n["parent"] is None] == [part.replace("_", "-")]
              and got["maps"] == 0 and got["vertices"] > 0, json.dumps(got)[:300])
        surfaces = sorted((n["original"], n["material"]) for n in nodes if n["material"] is not None)
        check(f"readers: GLTFLoader gives {name} the manifest's surfaces", surfaces == sorted((s["node"], s["surface"]) for s in entries[part]["subparts"]), str(surfaces))
        wanted, off = {f"mount:{m['id']}": m for m in mounts.get(part, [])}, []
        placed = {n["original"]: n for n in nodes if n["original"].startswith("mount:")}
        for m in set(wanted) & set(placed):
            x, y, z, w = placed[m]["quaternion"]
            if (math.dist(content_check.stand(placed[m]["position"]), wanted[m]["position_m"]) > 1e-5 or placed[m]["scale"] != [1, 1, 1]
                    or content_check.angle_between(content_check.quaternion(wanted[m]["rotation_deg"]), (x, -z, y, w)) > 0.001):
                off.append(placed[m])
        check(f"readers: GLTFLoader puts the mounts of {name} where the content has them", set(wanted) == set(placed) and not off, str(off or sorted(placed)))


def main(argv):
    if argv:
        if len(argv) != 2 or argv[0] != "--game":
            print("NOT RUN: takes --game and a folder, or nothing")
            return 2
        os.environ["MK_GAME"] = str(Path(argv[1]).resolve())
    game = content_check.game_folder() / "content"
    try:
        content, style = content_check.read_json(game / "core.json"), content_check.read_json(game / "style" / "anchor.json")
    except content_check.NotRun as e:
        print(f"NOT RUN: {e}")
        return 2
    with tempfile.TemporaryDirectory(prefix="mk-mech-") as t:
        for k, test in enumerate((lambda d: test_content(d, content, style), test_fit, test_compare, test_parts, test_readers)):
            folder = Path(t) / str(k)
            folder.mkdir()
            test(folder)
    print(f"{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
