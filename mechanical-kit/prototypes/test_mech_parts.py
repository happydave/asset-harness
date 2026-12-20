#!/usr/bin/env python3
"""The labour-frame parts' checks: check_mech_content.py, check_mech_fit.py, compare_parts.py --mech, and check_parts.py on this set.

  python3 mechanical-kit/prototypes/test_mech_parts.py [--game DIR]

DIR is a checkout of Dust and Steel, whose content and style the set is tested against; default the one that MK_GAME names, or else
`dust-and-steel` beside this repository's main clone.
Needs what test_part_nodes.py needs, and those two files (exit 2 without them). Faults go into copies, never into parts-mech/.
"""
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
        "assembly", "depth", "open joint", "joint", r"gap at \S+ m")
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
    check("content: the set passes, exit 0", code == 0 and ": 112 rows, 0 failed" in log, log[-1500:])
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
    whole("a part missing", {("ammo_bin", "present")}, change=lambda: (folder / "ammo_bin.glb").unlink())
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

    def changed(data, edit):
        data = copy.deepcopy(data)
        edit(data)
        return data
    turn = changed(mounts, lambda m: next(x for x in m["yard_torso"] if x["id"] == "left-arm")["rotation_deg"].__setitem__(1, 1))
    wide = changed(manifest, lambda m: m["parts"]["yard_torso"]["extent_m"]["max_m"].__setitem__(2, 1.35))
    case("an arm's mount turned is out of date", ["open joint"], "left-arm", mounts=turn, **shoulder)
    case("another extent of the torso is out of date", ["open joint"], "left-arm", manifest=wide, **shoulder)
    check("fit rows: depth is measured at points 20 mm apart", fit_check.SAMPLE_M == 0.02)


def test_fit(tmp):
    test_fit_rows()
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
    check("fit: the set passes, exit 0", code == 0 and "2 assemblies, 22 pairs, 65 rows, 0 failed" in log, log[-1500:])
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
    check("compare: the set is what the script builds, without maps", code == 0 and "11 parts compared" in log and ", 0 differ" in log and "PINNED" not in log, log[-900:])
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
    check("parts: the set passes, exit 0", code == 0 and "11 parts, 66 rows, 0 failed" in log, log[-900:])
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
