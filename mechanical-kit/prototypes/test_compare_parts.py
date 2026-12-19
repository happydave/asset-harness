#!/usr/bin/env python3
"""compare_parts.py, and the sphere order that lets a rebuild repeat.

  python3 mechanical-kit/prototypes/test_compare_parts.py

Needs what compare_parts.py needs, the maps included, and what test_check_parts.py needs to be imported. Exit 2 when the kit cannot
be rebuilt. Faults go into copies of the shipped parts, never into parts/.
"""
import base64
import contextlib
import copy
import hashlib
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import compare_parts
from test_check_parts import cut, rewrite
from test_part_nodes import BLENDER, HERE, PARTS, check, png, results

os.environ.setdefault("MK_MATERIALS", str(HERE / "materials"))
SCRIPTS = ("compare_parts.py", "name_part_roots.py", "blender_parts.py", "blender_texture_parts.py")
SMALL = 1e-6      # a tolerance in the comparison would let a change of this size through
NO_UV = "not compared"


def run(folder=None, scripts=HERE, **env):
    """Returns (exit code, {(part, row)}, output)."""
    p = subprocess.run([sys.executable, str(Path(scripts) / "compare_parts.py"), *([str(folder)] if folder else [])],
                       capture_output=True, text=True, timeout=900, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **env})
    failed = {tuple(line[5:].split(":")[0].split(" ", 1)) for line in p.stdout.splitlines() if line.startswith("FAIL ")}
    return p.returncode, failed, p.stdout + p.stderr


def state(folder):
    """The folder's own time, and each file's contents and time."""
    return folder.stat().st_mtime_ns, {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                                       for p in sorted(folder.iterdir())}


# ---- edits to a glb, each `change(gltf, data)` for `rewrite` ------------------
def accessor(gltf, key):
    """The first mesh's accessor for an attribute or its indices, and where its data starts."""
    prim = gltf["meshes"][0]["primitives"][0]
    a = gltf["accessors"][prim["indices"] if key == "indices" else prim["attributes"][key]]
    return a, gltf["bufferViews"][a["bufferView"]].get("byteOffset", 0) + a.get("byteOffset", 0)


def add_view(gltf, data, raw):
    data += b"\0" * (-len(data) % 4)
    gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(raw)})
    data += raw
    return len(gltf["bufferViews"]) - 1


def nudge(key, by=SMALL, element=5):
    """Adds `by` to the first number of one element."""
    def change(gltf, data):
        at = accessor(gltf, key)[1] + element * (8 if key.startswith("TEXCOORD") else 12)
        struct.pack_into("<f", data, at, struct.unpack_from("<f", data, at)[0] + by)
    return change


def triangles(edit):
    """Puts `edit` of the list of triangles, each a list of three vertex numbers, in place of it."""
    def change(gltf, data):
        a, start = accessor(gltf, "indices")
        letter = compare_parts.COMPONENTS[a["componentType"]]
        flat = struct.unpack_from(f"<{a['count']}{letter}", data, start)
        flat = [v for t in edit([list(flat[k:k + 3]) for k in range(0, len(flat), 3)]) for v in t]
        a.update(bufferView=add_view(gltf, data, struct.pack(f"<{len(flat)}{letter}", *flat)), count=len(flat), byteOffset=0)
    return change


def spare_vertex(gltf, data):
    """Adds a copy of the first vertex, which no triangle uses."""
    for key in gltf["meshes"][0]["primitives"][0]["attributes"]:
        (a, start), size = accessor(gltf, key), 8 if key.startswith("TEXCOORD") else 12
        raw = bytes(data[start:start + a["count"] * size] + data[start:start + size])
        a.update(bufferView=add_view(gltf, data, raw), count=a["count"] + 1)


def spare_normal(gltf, data):
    a, start = accessor(gltf, "NORMAL")
    a.update(bufferView=add_view(gltf, data, bytes(data[start:start + a["count"] * 12] + data[start:start + 12])), count=a["count"] + 1)


def second_buffer(gltf, data):
    """Moves the positions, doubled, to a buffer of their own outside the file's chunk."""
    a, start = accessor(gltf, "POSITION")
    raw = struct.pack(f"<{3 * a['count']}f", *(2 * v for v in struct.unpack_from(f"<{3 * a['count']}f", data, start)))
    gltf["buffers"].append({"byteLength": len(raw), "uri": "data:application/octet-stream;base64," + base64.b64encode(raw).decode()})
    gltf["bufferViews"].append({"buffer": 1, "byteLength": len(raw)})
    a.update(bufferView=len(gltf["bufferViews"]) - 1, byteOffset=0)


def sparse_indices(gltf, data):
    """Overrides the first 300 indices with 0, which takes 100 triangles away."""
    gltf["accessors"][gltf["meshes"][0]["primitives"][0]["indices"]]["sparse"] = {
        "count": 300, "indices": {"bufferView": add_view(gltf, data, struct.pack("<300H", *range(300))), "componentType": 5123},
        "values": {"bufferView": add_view(gltf, data, bytes(600))}}


def turned_round(gltf, data):
    """Lists the vertices from last to first, and the triangles too, each from its second corner."""
    count = accessor(gltf, "POSITION")[0]["count"]
    for key in gltf["meshes"][0]["primitives"][0]["attributes"]:
        (_, start), size = accessor(gltf, key), 8 if key.startswith("TEXCOORD") else 12
        rows = [bytes(data[start + k * size:start + (k + 1) * size]) for k in range(count)]
        data[start:start + count * size] = b"".join(reversed(rows))
    triangles(lambda ts: [[count - 1 - v for v in t[1:] + t[:1]] for t in reversed(ts)])(gltf, data)


def colour_attribute(gltf, data):
    count = accessor(gltf, "POSITION")[0]["count"]
    gltf["accessors"].append({"bufferView": add_view(gltf, data, struct.pack(f"<{3 * count}f", *[1.0] * 3 * count)),
                              "componentType": 5126, "count": count, "type": "VEC3"})
    gltf["meshes"][0]["primitives"][0]["attributes"]["COLOR_0"] = len(gltf["accessors"]) - 1


def picture(tmp, gltf, data):
    png(tmp / "other.png", (9, 9, 9))
    return add_view(gltf, data, (tmp / "other.png").read_bytes())


def material(gltf, node=None):
    piece, = [n for n in gltf["nodes"] if "mesh" in n and node in (None, n["name"])]
    return gltf["materials"][gltf["meshes"][piece["mesh"]]["primitives"][0]["material"]]


def named(gltf, name):
    node, = [n for n in gltf["nodes"] if n["name"] == name]
    return node


def recolour(gltf, _):
    material(gltf, "battery_lid")["pbrMetallicRoughness"]["baseColorFactor"][0] += SMALL


def exchange_slots(gltf, _):
    normal, base = material(gltf)["normalTexture"], material(gltf)["pbrMetallicRoughness"]["baseColorTexture"]
    normal["index"], base["index"] = base["index"], normal["index"]


def tile(gltf, _):
    material(gltf)["normalTexture"]["extensions"]["KHR_texture_transform"]["scale"][0] += SMALL


def no_maps(gltf, _):
    m = material(gltf)
    del m["normalTexture"], m["pbrMetallicRoughness"]["baseColorTexture"], m["pbrMetallicRoughness"]["metallicRoughnessTexture"]


def exchange_terminals(gltf, _):
    a, b = named(gltf, "battery_terminal_pos"), named(gltf, "battery_terminal_neg")
    a["mesh"], b["mesh"] = b["mesh"], a["mesh"]
    a, b = (gltf["meshes"][n["mesh"]]["primitives"][0] for n in (a, b))
    a["material"], b["material"] = b["material"], a["material"]


def drop_from_scene(gltf, _):
    gltf["scenes"][0]["nodes"] = []


def reparent(gltf, _):
    root, lid = named(gltf, "battery"), named(gltf, "battery_lid")
    lid["children"] = [root["children"].pop(root["children"].index(gltf["nodes"].index(named(gltf, "battery_terminal_pos"))))]


def animate(gltf, data):
    times = add_view(gltf, data, struct.pack("<2f", 0, 1))
    places = add_view(gltf, data, struct.pack("<6f", *[0.0] * 6))
    n = len(gltf["accessors"])
    gltf["accessors"] += [{"bufferView": times, "componentType": 5126, "count": 2, "type": "SCALAR", "min": [0], "max": [1]},
                          {"bufferView": places, "componentType": 5126, "count": 2, "type": "VEC3"}]
    gltf["animations"] = [{"channels": [{"sampler": 0, "target": {"node": 0, "path": "translation"}}],
                           "samplers": [{"input": n, "output": n + 1}]}]


def edits(tmp):
    """[(what, part, change, rows that fail)]"""
    moved = {"shape", "uv"}
    return [
        ("a vertex moved", "motor", nudge("POSITION"), moved),
        ("a normal changed", "motor", nudge("NORMAL"), moved),
        ("a triangle facing the other way", "motor", triangles(lambda t: [t[0][::-1], *t[1:]]), moved),
        ("a triangle replaced by a copy of another", "motor", triangles(lambda t: [t[1], *t[1:]]), moved),
        ("a triangle listed twice", "motor", triangles(lambda t: [*t, t[0]]), moved),
        ("a UV changed", "fin", nudge("TEXCOORD_0"), {"uv"}),
        # two corners of this triangle share their position and normal, so the UVs alone tell them apart
        ("a UV changed where two corners of a triangle coincide", "suspension", nudge("TEXCOORD_0", 0.001, 480), {"uv"}),
        ("a UV of the tablet changed", "tablet", nudge("TEXCOORD_0"), {"uv"}),
        ("a triangle taken out", "motor", triangles(lambda t: t[1:]), moved),
        ("a spare vertex", "rim", spare_vertex, {"vertices"}),
        ("a spare normal", "rim", spare_normal, {"vertices"}),
        ("a colour attribute added", "rim", colour_attribute, moved | {"vertices"}),
        ("stated bounds changed", "rim", lambda g, d: accessor(g, "POSITION")[0]["max"].__setitem__(0, 9.0), {"vertices"}),
        ("a colour changed", "battery", recolour, {"material"}),
        ("two texture slots exchanged", "seat", exchange_slots, {"material"}),
        ("a sampler's wrap changed", "seat", lambda g, d: g["samplers"][0].update(wrapS=33071), {"material"}),
        ("the tiling changed", "seat", tile, {"material"}),
        ("a material that uses none of the embedded maps", "seat", no_maps, {"material"}),
        ("an image replaced by another", "seat", lambda g, d: g["images"][0].update(bufferView=picture(tmp, g, d)), {"images", "material"}),
        ("an unused image added", "seat", lambda g, d: g["images"].append(
            {"bufferView": picture(tmp, g, d), "mimeType": "image/png", "name": "spare"}), {"images"}),
        ("the root moved", "fuel_tank", lambda g, d: named(g, "fuel-tank").update(translation=[0, SMALL, 0]), {"nodes"}),
        ("a role tag changed", "battery", lambda g, d: named(g, "battery_lid")["extras"].update(role="body"), {"nodes"}),
        ("a node dropped from the scene", "fuel_tank", drop_from_scene, {"nodes"}),
        ("an animation added", "fuel_tank", animate, {"nodes"}),
        ("a piece put under another", "battery", reparent, {"nodes"}),
        ("an unused material added", "fuel_tank", lambda g, d: g["materials"].append({"name": "spare"}), {"nodes"}),
        ("an unused sampler added", "seat", lambda g, d: g["samplers"].append({}), {"nodes"}),
        ("a copyright line added", "fuel_tank", lambda g, d: g["asset"].update(copyright="x"), {"nodes"}),
        ("a primitive of another mode", "rim", lambda g, d: g["meshes"][0]["primitives"][0].update(mode=5), {"vertices"}),
        ("the battery's terminals exchanged", "battery", exchange_terminals, moved | {"nodes", "vertices"}),
        ("the mesh taken off its node", "rim", lambda g, d: named(g, "rim").pop("mesh"), moved | {"nodes", "vertices", "material"}),
        ("a node renamed", "rim", lambda g, d: named(g, "rim").update(name="rin"), moved | {"nodes", "vertices", "material"}),
        ("vertices and triangles in another order", "engine_bell", turned_round, set()),
        ("a UV of the pinned part changed", "antenna", nudge("TEXCOORD_0"), {"uv shipped"}),
        ("the pinned part's material changed", "antenna", lambda g, d: material(g).update(doubleSided=False), {"material"}),
    ]


def test_edits(tmp, done):
    for what, part, change, want in edits(tmp):
        path = tmp / f"{part}.glb"
        shutil.copy(PARTS / path.name, path)
        rewrite(path, change)
        found = compare_parts.compare(compare_parts.read_part(path), compare_parts.read_part(done / path.name),
                                      compare_parts.PINNED.get(part))
        rows = {row for row, _ in found}
        check(f"{what}: fails {sorted(want) or 'nothing'}", rows == want and path.read_bytes() != (PARTS / path.name).read_bytes(), str(found)[:900])
        check(f"{what}: each difference is said in short", all(len(d) < 2000 for _, d in found), str([(row, len(d)) for row, d in found]))
        if what == "a triangle taken out":
            said, = [d for row, d in found if row == "shape"]
            check("a triangle taken out is counted as the rebuild's", "motor: 0 of its " in said and ", 1 of the rebuild's " in said, said)
        if "shape" in want:
            check(f"{what}: the UVs are said not to be compared", [d for row, d in found if row == "uv"] == [f"{NO_UV}: the shape differs"])


def test_pin(tmp, done):
    def rows(folder, pinned=compare_parts.PINNED):
        kept, compare_parts.PINNED = compare_parts.PINNED, pinned
        try:
            return {(part, row) for part, found in compare_parts.check(folder, done).items() for row, _ in found}
        finally:
            compare_parts.PINNED = kept

    folder = tmp / "pin"
    shutil.copytree(PARTS, folder)
    shutil.copy(done / "antenna.glb", folder / "antenna.glb")
    check("a pinned part whose file has the rebuild's UVs fails as an old pin alone", rows(folder) == {("antenna", "pin")}, str(rows(folder)))
    check("without the pin that file passes", rows(folder, {}) == set(), str(rows(folder, {})))
    aerial = {"aerial": copy.deepcopy(compare_parts.PINNED["antenna"])}
    check("a pin under another name fails as a pin, and leaves the antenna failing uv",
          rows(PARTS, aerial) == {("aerial", "pin"), ("antenna", "uv")}, str(rows(PARTS, aerial)))


def test_unread(tmp, done):
    """Data that read_part does not follow must not pass as the same."""
    folder = tmp / "unread"
    for what, change in (("positions in a second buffer", second_buffer), ("a sparse accessor", sparse_indices),
                         ("the data in another file", lambda g, d: g["buffers"][0].update(uri="rim.bin"))):
        shutil.copytree(PARTS, folder, dirs_exist_ok=True)
        rewrite(folder / "rim.glb", change)
        found = {part: rows for part, rows in compare_parts.check(folder, done).items() if rows}
        check(f"{what}: the part fails as files", [(part, row) for part, rows in found.items() for row, _ in rows] == [("rim", "files")]
              and "cannot be read" in found["rim"][0][1], str(found)[:900])
    shutil.copytree(done, tmp / "done")
    cut(tmp / "done" / "rim.glb")
    try:
        said = str(compare_parts.check(PARTS, tmp / "done"))
    except compare_parts.NotRun as e:
        said = f"NotRun {e}"
    except Exception as e:
        said = repr(e)
    check("a rebuilt part that cannot be read: not run", said.startswith("NotRun") and "rim" in said, said[:900])


def test_command(tmp):
    pinned = ("PINNED antenna", compare_parts.PINNED["antenna"]["exporter"], compare_parts.PINNED["antenna"]["why"], "the pin goes when")
    before = state(PARTS)
    code, failed, log = run()
    check("the shipped parts pass, exit 0", code == 0 and not failed and "22 parts compared" in log and ", 0 differ" in log, log[-1500:])
    check("a passing run prints the pin", all(word in log for word in pinned), log[-600:])

    bad = tmp / "bad"
    shutil.copytree(PARTS, bad)
    for part, change in (("battery", recolour), ("motor", nudge("POSITION")), ("tablet", nudge("TEXCOORD_0")), ("antenna", nudge("TEXCOORD_0")),
                         ("seat", lambda g, d: g["images"][0].update(bufferView=picture(tmp, g, d)))):
        rewrite(bad / f"{part}.glb", change)
    (bad / "decoupler.glb").unlink()
    shutil.copy(PARTS / "rim.glb", bad / "stray.glb")
    (bad / "nose_cone.glb").write_bytes((PARTS / "nose_cone.glb").read_bytes()[:5000])
    cut(bad / "fin.glb")
    want = {("battery", "material"), ("motor", "shape"), ("motor", "uv"), ("tablet", "uv"), ("antenna", "uv shipped"), ("seat", "images"),
            ("seat", "material"), ("decoupler", "files"), ("stray", "files"), ("nose_cone", "files"), ("fin", "files")}
    held = state(bad)
    code, failed, log = run(bad)
    check("nine faults in one folder fail their own parts and rows alone, exit 1", code == 1 and failed == want,
          f"missing {sorted(want - failed)}, not wanted {sorted(failed - want)}\n{log[-1500:]}")
    check("missing, extra and unreadable files are told apart", "FAIL decoupler files: missing" in log
          and "FAIL stray files: the scripts do not build it" in log and "FAIL nose_cone files: cannot be read" in log
          and "FAIL fin files: cannot be read" in log, log[-1500:])
    check("a failing run prints the pin", all(word in log for word in pinned), log[-600:])
    check("neither run changed the folder it compared", state(PARTS) == before and state(bad) == held)
    (tmp / "none").mkdir()
    code, failed, log = run(tmp / "none")
    check("an empty folder fails each part as missing, exit 1", code == 1 and len(failed) == 22 and {row for _, row in failed} == {"files"}, log[-900:])


def test_scripts(tmp):
    """Changes to the scripts, made in a copy of them, against the shipped parts."""
    folder = tmp / "scripts"
    folder.mkdir()
    for name in SCRIPTS:
        shutil.copy(HERE / name, folder / name)

    def changed(name, old, new):
        path = folder / name
        plain = path.read_text()
        assert plain.count(old) == 1, old
        path.write_text(plain.replace(old, new))
        try:
            return run(PARTS, folder)
        finally:
            path.write_text(plain)
    code, failed, log = changed("blender_parts.py", "sphere(0.025, (0, 0.57, 0))", "sphere(0.025, (0, 0.57, 0), '0' * 32)")
    check("a script that moves the antenna's UVs fails as the rebuild's alone", code == 1 and failed == {("antenna", "uv rebuilt")}, log[-900:])
    code, failed, log = changed("blender_texture_parts.py", "tint=(0.06301,", "tint=(0.06302,")
    check("a tint changed in the script fails as the battery's material", code == 1 and failed == {("battery", "material")}, log[-900:])
    code, failed, log = changed("blender_parts.py", "\ndef main():", "\ndel PARTS['fin']\n\ndef main():")
    check("a part the scripts stop building fails as files", code == 1 and failed == {("fin", "files")}, log[-900:])
    code, failed, log = changed("blender_texture_parts.py", "\ndef main():", "\ndel SKIN['fin']\n\ndef main():")
    check("a part left unskinned: not run", code == 2 and log.startswith("NOT RUN") and "['fin']" in log and not failed, log[-900:])


def test_not_run(tmp):
    def refused(label, want, **env):
        code, failed, log = run(PARTS, **env)
        check(f"{label}: not run, exit 2, with no row and no pass",
              code == 2 and log.startswith("NOT RUN") and want in log and not failed and "compared" not in log, f"{code} {log[-900:]}")

    def stand_in(name, version):
        path = tmp / name
        path.write_text(f'#!/bin/sh\n[ "$1" = --version ] && echo "Blender {version} LTS" && exit 0\ntouch "{path}-built"\nprintf "\\377"\n')
        path.chmod(0o755)
        return str(path)
    needed = compare_parts.BLENDER_VERSION
    refused("Blender missing", "did not run", MK_BLENDER=str(tmp / "no-blender"))
    refused("the maps missing", "MK_MATERIALS", MK_MATERIALS=str(tmp / "no-maps"))
    maps = tmp / "maps"
    shutil.copytree(os.environ["MK_MATERIALS"], maps, ignore=shutil.ignore_patterns("raw", "metal_panel_normal.png"))
    refused("one map missing", "metal_panel_normal.png", MK_MATERIALS=str(maps))
    for what, size in (("cut short", 40000), ("empty", 0)):
        shutil.copytree(os.environ["MK_MATERIALS"], maps, ignore=shutil.ignore_patterns("raw"), dirs_exist_ok=True)
        path, = maps.rglob("seat_fabric_normal.png")
        path.write_bytes(path.read_bytes()[:size])
        refused(f"a map {what}", "seat_fabric_normal.png", MK_MATERIALS=str(maps))
    code, failed, log = run(tmp / "no-parts")
    check("a folder that is not there: not run", code == 2 and log.startswith("NOT RUN") and "no-parts" in log and not failed, f"{code} {log[-900:]}")
    kept, tempfile.tempdir, out = tempfile.tempdir, str(tmp / "no-temp"), io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = compare_parts.main([str(PARTS)])
    except Exception as e:
        code = repr(e)
    finally:
        tempfile.tempdir = kept
    check("no temporary folder to build in: not run", code == 2 and out.getvalue().startswith("NOT RUN"), f"{code} {out.getvalue()[-900:]}")
    other = stand_in("other", "5.2.3")
    refused("another Blender", f"needs Blender {needed}; {other} is 5.2.3", MK_BLENDER=other)
    check("nothing is built with another Blender", not Path(f"{other}-built").exists())
    idle = stand_in("idle", needed)
    refused("a Blender that builds nothing", "no list of its parts", MK_BLENDER=idle)
    check("that Blender was asked to build", Path(f"{idle}-built").exists())
    kept, compare_parts.TIMEOUT = compare_parts.TIMEOUT, 0.001
    try:
        compare_parts.rebuild(tmp / "late")
        said = "it returned"
    except compare_parts.NotRun as e:
        said = str(e)
    finally:
        compare_parts.TIMEOUT = kept
    check("Blender out of time: not run", "timed out" in said, said)


def test_sphere(tmp):
    script = tmp / "sphere.py"
    script.write_text(f"""
import sys, types
sys.path.insert(0, {str(HERE)!r})
import bmesh, bpy
import blender_parts as b
b.reset()
heights = lambda o: [round(p.center.z, 6) for p in o.data.polygons]
down = heights(b.sphere(1, (0, 0, 0)))
turned = heights(b.sphere(1, (0, 0, 0), "3" * 32))
print("DOWN", all(down[k:k + 16] == sorted(set(down), reverse=True) for k in range(0, 512, 16)))
print("TURNED", all([sorted(set(down), reverse=True).index(z) for z in turned[k:k + 16]]
                    == [3, 11, 4, 12, 5, 13, 6, 14, 7, 0, 15, 8, 1, 9, 2, 10] for k in range(0, 512, 16)))
add = bpy.ops.mesh.primitive_uv_sphere_add

def other_rings(**k):
    add(segments=16, ring_count=32, **k)

def mixed_slices(**k):
    add(**k)
    me = bpy.context.active_object.data
    bm = bmesh.new(); bm.from_mesh(me)
    faces = list(bm.faces)
    level = lambda f: round(f.calc_center_median().z, 4)
    i = 0
    j, = [j for j in range(16, 32) if level(faces[j]) == level(faces[i])]
    faces[i], faces[j] = faces[j], faces[i]
    place = {{f: n for n, f in enumerate(faces)}}
    bm.faces.sort(key=place.__getitem__); bm.to_mesh(me); bm.free()

for wrong in (other_rings, mixed_slices):
    b.bpy = types.SimpleNamespace(context=bpy.context, ops=types.SimpleNamespace(mesh=types.SimpleNamespace(primitive_uv_sphere_add=wrong)))
    try:
        b.sphere(1, (0, 0, 0))
        print("TOOK", wrong.__name__)
    except ValueError as e:
        print("REFUSED", wrong.__name__, len(bpy.context.active_object.data.polygons), e)
""")
    p = subprocess.run([BLENDER, "--background", "--python-exit-code", "1", "--python", str(script), "--", "--out", str(tmp / "unused")],
                       capture_output=True, text=True, timeout=300, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    log = p.stdout + p.stderr
    check("without starts each slice runs from the top down", "DOWN True" in log, log[-900:])
    check("with starts each slice runs through the rings from its own", "TURNED True" in log, log[-900:])
    for wrong in ("other_rings", "mixed_slices"):
        check(f"a sphere of 512 faces with {wrong.replace('_', ' ')} is refused", f"REFUSED {wrong} 512 sphere: the faces from" in log, log[-900:])


def main():
    with tempfile.TemporaryDirectory(prefix="mk-compare-test-") as t:
        tmp = Path(t)
        try:
            done = compare_parts.rebuild(tmp / "kit")
        except compare_parts.NotRun as e:
            print(f"NOT RUN: {e}")
            return 2
        test_edits(tmp, done)
        test_pin(tmp, done)
        test_unread(tmp, done)
        test_command(tmp)
        test_scripts(tmp)
        test_not_run(tmp)
        test_sphere(tmp)
    print(f"{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
