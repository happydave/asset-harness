#!/usr/bin/env python3
"""Node names and mounts of the mechanical kit: both export scripts, name_part_roots.py and the shipped parts.

  python3 mechanical-kit/prototypes/test_part_nodes.py

Needs Blender (MK_BLENDER, default ~/blender-5.2/blender), Chromium, and the VRM gate's vendored three.js and
glTF validator (rigged-avatars/prototypes/vrm_gate/fetch_vendor.sh). The skins use small generated maps, so
the git-ignored material library is not needed.
"""
import copy
import functools
import hashlib
import http.server
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARTS = HERE.parent / "parts"
GATE = HERE.parents[1] / "rigged-avatars" / "prototypes" / "vrm_gate"
BLENDER = os.environ.get("MK_BLENDER") or str(Path.home() / "blender-5.2" / "blender")
sys.path[:0] = [str(HERE), str(GATE), str(GATE.parent)]
import browser  # noqa: E402
import name_part_roots  # noqa: E402

CAP = {"id": "cap", "position_m": [0, 0.78, 0]}
SIDE = {"id": "side", "position_m": [0.25, 0.4, 0.1], "rotation_deg": [20, 30, -90],
        "size_class": "S", "standard": "cm3"}
STRAP = {"id": "strap", "position_m": [0.1, 0.2, -0.05], "rotation_deg": [10, -40, 25]}
MOUNTS = {
    "fuel_tank": [CAP, SIDE],
    "suspension": [],
    "dish_small": [{"id": "feed", "position_m": [0, 0, 0.1]}],
    "battery": [STRAP],
    "antenna": [CAP],     # not built by --only below
}
BUILT = "fuel_tank,suspension,rim,dish_small,battery"

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"[{'ok' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail and not ok else ""))


def run_blender(script, *args):
    """Returns (exit code, output)."""
    p = subprocess.run([BLENDER, "--background", "--python-exit-code", "1", "--python", str(HERE / script),
                        "--", *map(str, args)], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    return p.returncode, p.stdout + p.stderr


def expected(mount, scale=1.0):
    """The glTF translation and quaternion (x, y, z, w) of a mount given in the +Y-up part frame."""
    quat = (0.0, 0.0, 0.0, 1.0)
    for axis, deg in enumerate(mount.get("rotation_deg", [0, 0, 0])):
        half = math.radians(deg) / 2
        turn = [0.0, 0.0, 0.0, math.cos(half)]
        turn[axis] = math.sin(half)
        quat = multiply(turn, quat)       # a later axis turns about the parent's axes, so it goes on the left
    x, y, z = (c * scale for c in mount["position_m"])
    return (x, z, -y), (quat[0], quat[2], -quat[1], quat[3])


def multiply(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def near(a, b):
    return all(abs(x - y) < 1e-4 for x, y in zip(a, b))


def root_of(path):
    gltf, _ = name_part_roots.read_glb(path)
    return gltf, name_part_roots.root_node(gltf, path)


def children(gltf, root):
    return {gltf["nodes"][i]["name"]: gltf["nodes"][i] for i in root.get("children", [])}


def check_mounts(label, path, want_root, mounts, scale=1.0):
    gltf, root = root_of(path)
    check(f"{label}: root is {want_root}", root["name"] == want_root, root["name"])
    kids = children(gltf, root)
    names = sorted(n["name"] for n in gltf["nodes"] if n["name"].startswith("mount"))
    check(f"{label}: mount nodes are those in the data, under the root",
          names == sorted(f"mount:{m['id']}" for m in mounts) and all(n in kids for n in names), str(names))
    for m in mounts:
        node = kids.get(f"mount:{m['id']}", {"translation": [9, 9, 9]})
        pos, quat = expected(m, scale)
        got_q = node.get("rotation", [0, 0, 0, 1])
        check(f"{label}: mount:{m['id']} position", near(node.get("translation", [0, 0, 0]), pos),
              f"{node.get('translation')} want {pos}")
        check(f"{label}: mount:{m['id']} rotation", near(got_q, quat) or near(got_q, [-c for c in quat]),
              f"{got_q} want {quat}")
    return gltf, kids


def png(path, rgb):
    raw = b"".join(b"\0" + bytes(rgb) * 8 for _ in range(8))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def write_materials(folder):
    for name in ("white_hull", "metal_panel", "battery"):
        (folder / name).mkdir(parents=True)
        png(folder / name / f"{name}_albedo.png", (200, 120, 40))
        png(folder / name / f"{name}_normal.png", (128, 128, 255))
        png(folder / name / f"{name}_metallic_roughness.png", (0, 128, 200))


def rename_root(src, dst, name):
    """A copy of a glb whose root has another name."""
    gltf, rest = name_part_roots.read_glb(src)
    name_part_roots.root_node(gltf, src)["name"] = name
    write_glb(dst, gltf, rest)


def write_glb(path, gltf, rest):
    text = json.dumps(gltf).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(text) + len(rest), len(text), b"JSON") +
                     text + rest)


def test_export(tmp):
    data = tmp / "mounts.json"
    data.write_text(json.dumps(MOUNTS))
    geo = tmp / "geo"
    code, log = run_blender("blender_parts.py", "--out", geo, "--only", BUILT, "--mounts", data)
    check("export runs", code == 0, log[-600:])
    check("export builds --only's parts alone", sorted(p.stem for p in geo.glob("*.glb")) == sorted(BUILT.split(",")))
    gltf, kids = check_mounts("fuel_tank", geo / "fuel_tank.glb", "fuel-tank", MOUNTS["fuel_tank"])
    side = kids.get("mount:side", {})
    check("fuel_tank: mount:side has the transform worked out by hand",
          near(side.get("translation", [9] * 3), (0.25, 0.1, -0.4)) and
          near(side.get("rotation", [9] * 4), [c * math.copysign(1, side.get("rotation", [9] * 4)[3])
                                              for c in (0.298836, -0.704416, -0.061628, 0.640856)]), str(side))
    check_mounts("suspension (empty list)", geo / "suspension.glb", "suspension", [])
    check_mounts("rim (not in the data)", geo / "rim.glb", "rim", [])
    check_mounts("dish_small", geo / "dish_small.glb", "dish-small", MOUNTS["dish_small"])
    check_mounts("battery", geo / "battery.glb", "battery", MOUNTS["battery"])

    code, log = run_blender("blender_parts.py", "--out", tmp / "big", "--only", "fuel_tank", "--mounts", data,
                            "--cell-size", "1.0")
    check("export at cell size 1.0 runs", code == 0, log[-600:])
    check_mounts("fuel_tank at cell size 1.0", tmp / "big" / "fuel_tank.glb", "fuel-tank", MOUNTS["fuel_tank"], 2.0)
    return geo


def test_refusals(tmp):
    def side(**change):
        return {"fuel_tank": [CAP, {**SIDE, **change}]}
    misspelled = {k: v for k, v in SIDE.items() if k != "rotation_deg"} | {"rotation_degs": [20, 30, -90]}
    cases = {
        "an unknown part": ({"fuel_tank": [CAP], "no_such_part": [CAP]}, "no_such_part"),
        "an id with an underscore": (side(id="left_side"), "left_side"),
        "an id used twice": (side(id="cap"), "cap"),
        "a vector of two numbers": (side(position_m=[0.25, 0.4]), "position_m"),
        "a vector holding a string": (side(rotation_deg=[20, "30", -90]), "rotation_deg"),
        "a vector holding NaN": (side(position_m=[0.25, math.nan, 0.1]), "position_m"),
        "a misspelled key": ({"fuel_tank": [CAP, misspelled]}, "rotation_degs"),
        "a part given twice": (f'{{"fuel_tank": [{json.dumps(CAP)}], "fuel_tank": []}}', "'fuel_tank' used twice"),
        "an empty object for a part's list": ({"fuel_tank": {}}, "fuel_tank: not a list"),
        "a mount that is not an object": ({"fuel_tank": [CAP, "side"]}, "fuel_tank: not a list"),
        "a list for the whole file": ([CAP], "not an object keyed by part"),
    }
    for n, (label, (data, offender)) in enumerate(cases.items()):
        out, path = tmp / f"refused{n}", tmp / f"refused{n}.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        code, log = run_blender("blender_parts.py", "--out", out, "--only", "tire,fuel_tank", "--mounts", path)
        errors = [line for line in log.splitlines() if line.startswith("ValueError: mounts: ")]
        check(f"refuses {label}, exporting nothing",
              code != 0 and not list(out.glob("*.glb")) and len(errors) == 1 and offender in errors[0],
              f"exit {code}, {errors}, {[p.name for p in out.glob('*.glb')]}")


def test_skin(tmp, geo):
    mats = tmp / "materials"
    write_materials(mats)
    out = tmp / "skinned"
    code, log = run_blender("blender_texture_parts.py", "--in", geo, "--materials", mats, "--out", out,
                            "--only", "fuel_tank,battery,suspension")
    check("skinning runs", code == 0, log[-600:])
    gltf, _ = check_mounts("skinned fuel_tank", out / "fuel_tank.glb", "fuel-tank", MOUNTS["fuel_tank"])
    check("skinned fuel_tank keeps a material with three maps",
          len(gltf["materials"]) == 1 and len(gltf["textures"]) == 3, str(gltf.get("materials")))
    check_mounts("skinned suspension", out / "suspension.glb", "suspension", [])
    gltf, kids = check_mounts("skinned battery", out / "battery.glb", "battery", MOUNTS["battery"])
    roles = {n: k.get("extras") for n, k in kids.items() if not n.startswith("mount:")}
    check("skinned battery keeps its four tagged pieces", roles == {
        "battery_body": {"role": "body"}, "battery_lid": {"role": "lid"},
        "battery_terminal_pos": {"role": "terminal", "polarity": "positive"},
        "battery_terminal_neg": {"role": "terminal", "polarity": "negative"}}, str(roles))

    old = tmp / "old_names"
    old.mkdir()
    for part in ("fuel_tank", "battery"):
        rename_root(geo / f"{part}.glb", old / f"{part}.glb", "Cylinder")
    code, log = run_blender("blender_texture_parts.py", "--in", old, "--materials", mats, "--out", tmp / "renamed")
    check("skinning old-named inputs runs", code == 0, log[-600:])
    for part, want in (("fuel_tank", "fuel-tank"), ("battery", "battery")):
        _, root = root_of(tmp / "renamed" / f"{part}.glb")
        check(f"skinning names the root of an old-named {part}", root["name"] == want, root["name"])
    return out


def test_rename_tool(tmp):
    glb = tmp / "solar_panel_2x1.glb"
    rename_root(PARTS / "solar_panel_2x1.glb", glb, "Cube")
    before, rest = name_part_roots.read_glb(glb)
    check("rename reports a change", name_part_roots.name_root(glb) is True)
    after, rest_after = name_part_roots.read_glb(glb)
    check("rename names the root in the ID's spelling", root_of(glb)[1]["name"] == "solar-panel-2x1")
    check("rename leaves the binary chunk alone", hashlib.sha256(rest).digest() == hashlib.sha256(rest_after).digest())
    expect = copy.deepcopy(before)
    name_part_roots.root_node(expect, glb)["name"] = "solar-panel-2x1"
    check("rename changes nothing else in the JSON", expect == after)
    data = glb.read_bytes()
    check("a second rename does nothing", name_part_roots.name_root(glb) is False and glb.read_bytes() == data)

    two = tmp / "two_roots.glb"
    before["nodes"].append({"name": "stray"})
    before["scenes"][0]["nodes"].append(len(before["nodes"]) - 1)
    write_glb(two, before, rest)
    data = two.read_bytes()
    try:
        name_part_roots.name_root(two)
        refused = False
    except ValueError as e:
        refused = "2 root nodes" in str(e)
    check("a file with two roots is refused and left alone", refused and two.read_bytes() == data)


def test_shipped(tmp, skinned):
    shipped = sorted(PARTS.glob("*.glb"))
    catalog = json.loads((PARTS / "manifest.json").read_text())["parts"]
    check("the shipped glbs are the manifest's", {p.name for p in shipped} == {v["file"] for v in catalog.values()})
    validator = GATE / "vendor" / "gltf_validator" / "gltf_validator"
    for glb in shipped:
        gltf, root = root_of(glb)
        mounts = [n["name"] for n in gltf["nodes"] if n["name"].startswith("mount")]
        check(f"shipped {glb.stem}: root named, no mounts", root["name"] == glb.stem.replace("_", "-") and not mounts,
              f"{root['name']} {mounts}")
        issues = json.loads(subprocess.run([str(validator), "-o", str(glb)], capture_output=True, text=True,
                                           timeout=120).stdout)["issues"]
        check(f"shipped {glb.stem}: no glTF errors", issues["numErrors"] == 0, str(issues["messages"])[:300])

    root = tmp / "site"
    root.mkdir()
    shutil.copy(HERE / "load_page.html", root / "page.html")
    (root / "vendor").symlink_to(GATE / "vendor")
    (root / "test_fuel_tank.glb").symlink_to(skinned / "fuel_tank.glb")
    for glb in shipped:
        (root / glb.name).symlink_to(glb)
    files = [g.name for g in shipped] + ["test_fuel_tank.glb"]
    (root / "job.json").write_text(json.dumps(files))
    handler = functools.partial(browser._Quiet, directory=str(root))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        dom = browser._run_page(browser._chromium(), f"http://127.0.0.1:{server.server_address[1]}/page.html",
                                tmp / "profile")
    finally:
        server.shutdown()
        server.server_close()
    loaded = json.loads(browser._extract(dom, "result"))
    for name in files:
        got = loaded.get(name) or {"error": "no result"}
        top = [n["original"] for n in got.get("nodes", []) if n["parent"] is None]
        want = "fuel-tank" if name.startswith("test_") else Path(name).stem.replace("_", "-")
        maps = 12 if name == "battery.glb" else 3
        check(f"GLTFLoader loads {name} with its root name and {maps} maps",
              got.get("roots") == 1 and top == [want] and got["maps"] == maps and got["vertices"] > 0,
              json.dumps(got)[:300])
    seen = {n["original"]: n["name"] for n in loaded["test_fuel_tank.glb"].get("nodes", [])}
    check("GLTFLoader strips the colon and keeps the original in userData.name",
          seen == {"fuel-tank": "fuel-tank", "mount:cap": "mountcap", "mount:side": "mountside"}, str(seen))


def main():
    with tempfile.TemporaryDirectory(prefix="mk-nodes-") as t:
        tmp = Path(t)
        geo = test_export(tmp)
        test_refusals(tmp)
        skinned = test_skin(tmp, geo)
        test_rename_tool(tmp)
        test_shipped(tmp, skinned)
    print(f"{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
