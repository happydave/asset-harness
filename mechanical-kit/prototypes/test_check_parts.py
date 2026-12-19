#!/usr/bin/env python3
"""The parts' contract: check_parts.py, what both export scripts build, and the shipped parts.

  python3 mechanical-kit/prototypes/test_check_parts.py

Needs what test_part_nodes.py needs, and Pillow. The skins use small generated maps, so the git-ignored material
library is not needed.
"""
import copy
import io
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

import check_parts
from name_part_roots import read_glb
from test_part_nodes import HERE, PARTS, check, png, results, run_blender, write_glb

MANIFEST = json.loads((PARTS / "manifest.json").read_text())
WINDOW = [v / 512 for v in (44, 114, 228, 398)]      # left, top, right, bottom of the tablet's map
PLAIN = [v / 512 for v in (330, 270, 450, 340)]


def failing(manifest, measured, only=None):
    """{(part, row)} of the failed rows."""
    return {(r["part"], r["row"]) for r in check_parts.rows(manifest, measured)
            if not r["pass"] and (only is None or r["row"] in only)}


def test_rows():
    blue = [0.1, 0.2, 0.3, 1.0]
    box = {"min": [-1.0, 0.0, -1.0], "max": [1.0, 2.0, 1.0]}
    manifest = {"texture_size": 512, "parts": {
        "plain": {"file": "plain.glb", "bounds_m": box},
        "split": {"file": "split.glb", "bounds_m": box,
                  "subparts": [{"node": "body", "base_color_factor": blue}, {"node": "lid"}]}}}
    good = {"roots": [{}], "bounds": box, "groups": 1, "images": [[512, 512]] * 3}
    measured = {"plain.glb": {**good, "factors": {"plain": [check_parts.WHITE]}},
                "split.glb": {**good, "factors": {"body": [blue], "lid": [check_parts.WHITE]}}}
    checked = check_parts.rows(manifest, measured)
    check("a good folder has six rows a part, all passing", len(checked) == 12 and all(r["pass"] for r in checked),
          str(checked))

    def case(label, want, part="plain", drop_bounds=False, **change):
        """The part's measurements with a change fail `want` alone."""
        man, got = copy.deepcopy((manifest, measured))
        got[f"{part}.glb"].update(change)
        if drop_bounds:
            del man["parts"][part]["bounds_m"]
        seen = failing(man, got)
        check(f"rows: {label}", seen == ({(part, want)} if want else set()), str(seen))

    def moved(corner, axis, by):
        bounds = copy.deepcopy(box)
        bounds[corner][axis] += by
        return bounds

    missing = {k: v for k, v in measured.items() if k != "plain.glb"}
    check("rows: a missing glb fails files alone", failing(manifest, missing) == {("plain", "files")})
    extra = {**measured, "stray.glb": measured["plain.glb"]}
    check("rows: a glb not in the manifest fails files alone", failing(manifest, extra) == {("stray", "files")})
    turned = [0, math.sin(0.01), 0, math.cos(0.01)]
    case("a moved root", "root", roots=[{"translation": [0, 0.001, 0]}])
    case("a root moved 0.02 mm", "root", roots=[{"translation": [0, 0, 2e-5]}])
    case("a turned root", "root", roots=[{"rotation": turned}])
    case("a scaled root", "root", roots=[{"scale": [1, 1, 1.01]}])
    case("a root with a matrix", "root", roots=[{"matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0.2, 0, 1]}])
    case("two roots", "root", roots=[{}, {}])
    case("no root", "root", roots=[])
    case("an identity written out passes", None, roots=[copy.deepcopy(check_parts.IDENTITY)])
    for corner in ("min", "max"):
        for axis in range(3):
            for sign in (1, -1):
                case(f"{corner} {'xyz'[axis]} off by {sign * 0.6} mm", "bounds", bounds=moved(corner, axis, sign * 0.0006))
                case(f"{corner} {'xyz'[axis]} off by {sign * 0.4} mm passes", None,
                     bounds=moved(corner, axis, sign * 0.0004))
    case("a part without bounds_m", "bounds", drop_bounds=True)
    case("two groups", "pieces", groups=2)
    case("no image", "texture", images=[])
    case("one image of another size", "texture", images=[[512, 512], [256, 256], [512, 512]])
    case("an image that is not square", "texture", images=[[512, 512], [512, 256], [512, 512]])
    for stated, images, want in (([], [], set()), ([], [[512, 512]], {("plain", "texture")}), (["albedo"], [], {("plain", "texture")})):
        man, got = copy.deepcopy((manifest, measured))
        man["parts"]["plain"]["embedded_maps"], got["plain.glb"]["images"] = stated, images
        seen = failing(man, got)
        check(f"rows: embedded_maps {stated} with {len(images)} images {'fails texture' if want else 'passes'}", seen == want, str(seen))
    off = [0.1, 0.2002, 0.3, 1.0]
    case("a colour off by 2e-4", "colour", "split", factors={"body": [off], "lid": [check_parts.WHITE]})
    case("a stated colour that is not there", "colour", "split",
         factors={"body": [check_parts.WHITE], "lid": [check_parts.WHITE]})
    case("a colour the manifest does not state", "colour", "split", factors={"body": [blue], "lid": [blue]})
    case("a colour on a part without pieces", "colour", factors={"plain": [blue]})
    case("a stated piece that is not there", "colour", "split", factors={"body": [blue]})


def cubes(path, *boxes, split=False, sheet=False):
    """A glb of one mesh holding a box for each (centre, size); one number is a cube's size. `split` gives each face
    its own corners, as an exporter does along hard edges. `sheet` adds a 1 m square in the plane x = 0."""
    points, faces = [], []
    if sheet:
        points, faces = [(0, -0.5, -0.5), (0, 0.5, -0.5), (0, 0.5, 0.5), (0, -0.5, 0.5)], [0, 1, 2, 0, 2, 3]
    for (x, y, z), size in boxes:
        base = len(points)
        a, b, c = size if isinstance(size, tuple) else (size,) * 3
        points += [(x + i * a / 2, y + j * b / 2, z + k * c / 2)
                   for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)]
        for quad in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
            a, b, c, d = (base + q for q in quad)
            faces += [a, b, c, a, c, d]
    if split:
        points, faces = [points[i] for i in faces], list(range(len(faces)))
    data = struct.pack(f"<{3 * len(points)}f{len(faces)}I", *(v for p in points for v in p), *faces)
    middle = 12 * len(points)
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": "cubes", "mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
            "buffers": [{"byteLength": len(data)}],
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": middle},
                            {"buffer": 0, "byteOffset": middle, "byteLength": len(data) - middle}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(points), "type": "VEC3",
                           "min": [min(p[k] for p in points) for k in range(3)],
                           "max": [max(p[k] for p in points) for k in range(3)]},
                          {"bufferView": 1, "componentType": 5125, "count": len(faces), "type": "SCALAR"}]}
    write_glb(path, gltf, struct.pack("<I4s", len(data), b"BIN\0") + data)


def test_measure(tmp):
    folder = tmp / "cubes"
    folder.mkdir()
    cases = {
        "apart_1mm": (2, [((0, 0, 0), 0.1), ((0.101, 0, 0), 0.1)]),
        "apart_200um": (2, [((0, 0, 0), 0.1), ((0.1002, 0, 0), 0.1)]),
        "apart_50um": (1, [((0, 0, 0), 0.1), ((0.10005, 0, 0), 0.1)]),
        "inside": (1, [((0, 0, 0), 0.1), ((0.01, 0.01, 0.01), 0.02)]),
        "inside_listed_first": (1, [((0.01, 0.01, 0.01), 0.02), ((0, 0, 0), 0.1)]),
        "crossing": (1, [((0, 0, 0), (0.3, 0.02, 0.02)), ((0, 0, 0), (0.02, 0.3, 0.01))]),     # no corner in the other
        "row_of_three": (1, [((0, 0, 0), 0.1), ((0.10005, 0, 0), 0.1), ((0.2001, 0, 0), 0.1)]),     # the walk starts at the last
        "two_and_one": (2, [((0, 0, 0), 0.1), ((0.5, 0, 0), 0.1), ((0.10005, 0, 0), 0.1)]),
    }
    for name, (_, boxes) in cases.items():
        cubes(folder / f"{name}.glb", *boxes)
    for name, box in (("before_a_sheet", ((0.2, 0, 0), 0.02)), ("behind_a_sheet", ((-0.2, 0, 0), 0.02))):
        cases[name] = (2, [box])
        cubes(folder / f"{name}.glb", box, sheet=True)
    cases["on_a_sheet"] = (1, [((0.01, 0, 0), 0.02)])
    cubes(folder / "on_a_sheet.glb", *cases["on_a_sheet"][1], sheet=True)
    for name in ("inside", "apart_1mm"):
        cases[f"{name}_split"] = cases[name]
        cubes(folder / f"{name}_split.glb", *cases[name][1], split=True)
    cubes(folder / "frame.glb", ((1, 2, 3), 0.1))
    measured = check_parts.measure(folder)
    for name, (want, _) in cases.items():
        got = measured[f"{name}.glb"]["groups"]
        check(f"pieces: {name} is {want} group(s)", got == want, str(got))
    bounds = measured["frame.glb"]["bounds"]
    check("bounds are in the part's frame: the file's (1, 2, 3) is (1, -3, 2)",
          check_parts.near(bounds["min"], [0.95, -3.05, 1.95], 1e-5) and
          check_parts.near(bounds["max"], [1.05, -2.95, 2.05], 1e-5), str(bounds))


def read_mesh(path):
    """(points in the part's frame, UVs, triangles) of a glb with one primitive."""
    gltf, rest = read_glb(path)
    prim = gltf["meshes"][0]["primitives"][0]

    def read(index):
        a = gltf["accessors"][index]
        view = gltf["bufferViews"][a["bufferView"]]
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[a["type"]]
        kind = {5126: "f", 5123: "H", 5125: "I"}[a["componentType"]]
        values = struct.unpack_from(f"<{width * a['count']}{kind}", rest,
                                    8 + view.get("byteOffset", 0) + a.get("byteOffset", 0))
        return [values[i:i + width] for i in range(0, len(values), width)]
    points = [(x, -z, y) for x, y, z in read(prim["attributes"]["POSITION"])]
    corners = [c for c, in read(prim["indices"])]
    uvs = read(prim["attributes"]["TEXCOORD_0"]) if "TEXCOORD_0" in prim["attributes"] else None
    return points, uvs, [corners[i:i + 3] for i in range(0, len(corners), 3)]


def islands(points, triangles):
    """The distinct corners of each piece of a mesh."""
    key = [tuple(round(c, 5) for c in p) for p in points]
    group = {k: {k} for k in key}
    for t in triangles:
        merged = set().union(*(group[key[i]] for i in t))
        for k in merged:
            group[k] = merged
    return list({id(g): g for g in group.values()}.values())


def test_geometry(tmp):
    geo, mounts = tmp / "geo", tmp / "mounts.json"
    code, log = run_blender("blender_parts.py", "--out", geo)
    check("the 22-part build runs", code == 0 and len(list(geo.glob("*.glb"))) == 22, log[-600:])
    measured = check_parts.measure(geo)
    seen = failing(MANIFEST, measured, ("files", "root", "bounds", "pieces"))
    check("every part built from the script passes files, root, bounds and pieces", len(measured) == 22 and not seen,
          str(sorted(seen)))
    built = json.loads((geo / "manifest.json").read_text())["parts"]
    differ = {p: (v["verts"], MANIFEST["parts"][p]["verts"]) for p, v in built.items()
              if v["verts"] != MANIFEST["parts"][p]["verts"]}
    check("the shipped manifest has the script's vertex counts", len(built) == 22 and not differ, str(differ))

    points, _, triangles = read_mesh(geo / "steering_wheel.glb")
    spokes = [sorted(g) for g in islands(points, triangles) if len(g) == 8]
    centres = sorted(math.degrees(math.atan2(sum(p[1] for p in s), sum(p[0] for p in s))) % 360 for s in spokes)
    check("the spokes are centred at 90, 210 and 330 degrees", check_parts.near(centres, [90.0, 210.0, 330.0], 1.0),
          str(centres))
    for s in spokes:
        centre = math.degrees(math.atan2(sum(p[1] for p in s), sum(p[0] for p in s)))
        long = [math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) for a in s for b in s
                if a < b and abs(math.dist(a, b) - 0.16) < 1e-4]
        turn = [abs((d - centre + 90) % 180 - 90) for d in long]
        check(f"the spoke at {centre % 360:.0f} degrees lies along its radius", len(turn) == 4 and max(turn) < 1,
              f"{len(turn)} long edges, off by {turn}")

    code, log = run_blender("blender_parts.py", "--out", tmp / "big", "--only", "dish_large", "--cell-size", "1.0")
    check("dish_large at cell size 1.0 builds", code == 0, log[-600:])
    twice = {"parts": {"dish_large": {"file": "dish_large.glb", "bounds_m": {
        k: [2 * c for c in v] for k, v in MANIFEST["parts"]["dish_large"]["bounds_m"].items()}}}}
    big = check_parts.measure(tmp / "big")
    check("dish_large at cell size 1.0 has an identity root and twice the bounds",
          not failing(twice, big, ("files", "root", "bounds")), str(big))

    mounts.write_text(json.dumps({"fuel_tank": [{"id": "far", "position_m": [0, 1, 1]}]}))
    code, log = run_blender("blender_parts.py", "--out", tmp / "mounted", "--only", "fuel_tank", "--mounts", mounts)
    names = [n["name"] for n in read_glb(tmp / "mounted" / "fuel_tank.glb")[0]["nodes"]] if code == 0 else log[-600:]
    tank = {"parts": {"fuel_tank": MANIFEST["parts"]["fuel_tank"]}}
    check("a mount away from the part changes neither its bounds nor its pieces", "mount:far" in names and
          not failing(tank, check_parts.measure(tmp / "mounted"), ("files", "bounds", "pieces")), str(names))
    return geo


def test_skin(tmp, geo):
    mats = tmp / "materials"
    for name in ("battery", "metal_panel", "screen_ui", "white_hull"):
        (mats / name).mkdir(parents=True)
        for kind in ("albedo", "normal", "metallic_roughness"):
            png(mats / name / f"{name}_{kind}.png", (128, 128, 255))
    out = tmp / "skinned"
    code, log = run_blender("blender_texture_parts.py", "--in", geo, "--materials", mats, "--out", out,
                            "--only", "battery,fuel_tank,tablet")
    check("skinning runs", code == 0, log[-600:])
    battery = check_parts.read_json_side(out / "battery.glb")
    want = {s["node"]: s["base_color_factor"] for s in MANIFEST["parts"]["battery"]["subparts"]}
    check("the skinned battery has the manifest's four colours", set(battery["factors"]) == set(want) and
          all(check_parts.near(f, want[n], 1e-4) for n, fs in battery["factors"].items() for f in fs),
          str(battery["factors"]))
    check("maps are embedded at the size supplied", battery["images"] and
          all(i == [8, 8] for i in battery["images"]), str(battery["images"]))
    surfaces = [m["pbrMetallicRoughness"] for m in read_glb(out / "fuel_tank.glb")[0]["materials"]]
    check("a part without a tint has a map and no colour factor",
          len(surfaces) == 1 and "baseColorTexture" in surfaces[0] and "baseColorFactor" not in surfaces[0],
          str(surfaces))

    points, uvs, triangles = read_mesh(out / "tablet.glb")

    def faces_front(t):
        a, b, c = (points[i] for i in t)
        u, v = ([q[k] - a[k] for k in range(3)] for q in (b, c))
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        return n[2] > 0.999 * math.hypot(*n) > 0
    front = {i for t in triangles if faces_front(t) for i in t}
    rest = {i for t in triangles if not faces_front(t) for i in t}
    x0, x1, y0, y1 = (f(points[i][k] for i in front) for k in (0, 1) for f in (min, max))
    left, top, right, bottom = WINDOW
    placed = [check_parts.near(list(uvs[i]), [left if points[i][0] - x0 < 1e-6 else right,
                                              bottom if points[i][1] - y0 < 1e-6 else top], 1e-3) for i in front]
    check("the tablet's flat front shows the window, upright", len(front) == 4 and all(placed),
          str([(points[i], uvs[i]) for i in front]))
    u, v = ([uvs[i][k] for i in front] for k in (0, 1))
    shape = (max(u) - min(u)) / (max(v) - min(v)) / ((x1 - x0) / (y1 - y0))
    check("the tablet's window has the front's proportions", abs(shape - 1) < 0.01, str(shape))
    left, top, right, bottom = PLAIN
    stray = [uvs[i] for i in rest if not (left - 1e-3 <= uvs[i][0] <= right + 1e-3 and
                                          top - 1e-3 <= uvs[i][1] <= bottom + 1e-3)]
    check("the tablet's other faces show the plain patch", len(rest) > 100 and not stray, f"{len(rest)} corners, {stray[:4]}")


def rewrite(path, change):
    """Rewrite a glb after `change(gltf, data)`, where `data` is its binary chunk, padded to four bytes."""
    gltf, rest = read_glb(path)
    data = bytearray(rest[8:])
    change(gltf, data)
    data += b"\0" * (-len(data) % 4)
    gltf["buffers"][0]["byteLength"] = len(data)
    write_glb(path, gltf, struct.pack("<I4s", len(data), b"BIN\0") + data)


def run_check(folder, **env):
    p = subprocess.run([sys.executable, str(HERE / "check_parts.py"), *([str(folder)] if folder else [])],
                       capture_output=True, text=True, timeout=300, env={**os.environ, **env})
    failed = {tuple(line.split(":")[0].split()[1:3]) for line in p.stdout.splitlines() if line.startswith("FAIL ")}
    return p.returncode, failed, p.stdout + p.stderr


def test_command(tmp):
    code, failed, log = run_check(None)
    check("the shipped parts pass, exit 0", code == 0 and "22 parts, 132 rows, 0 failed" in log, log[-1500:])

    bad = tmp / "bad"
    shutil.copytree(PARTS, bad)

    def move_root(gltf, _):
        gltf["nodes"][gltf["scenes"][0]["nodes"][0]]["translation"] = [0, 0.21, 0]

    def recolour(gltf, _):
        lid, = [n for n in gltf["nodes"] if n["name"] == "battery_lid"]
        material = gltf["materials"][gltf["meshes"][lid["mesh"]]["primitives"][0]["material"]]
        material["pbrMetallicRoughness"]["baseColorFactor"][0] += 0.01

    def small_map(gltf, data):
        png(tmp / "small.png", (9, 9, 9))
        image = (tmp / "small.png").read_bytes()
        data += b"\0" * (-len(data) % 4)
        gltf["images"][1]["bufferView"] = len(gltf["bufferViews"])
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(image)})
        data += image
    rewrite(bad / "fuel_tank.glb", move_root)
    rewrite(bad / "battery.glb", recolour)
    rewrite(bad / "fin.glb", small_map)
    rewrite(bad / "seat.glb", lambda gltf, data: None)
    (bad / "motor.glb").unlink()
    shutil.copy(PARTS / "rim.glb", bad / "stray.glb")
    code, failed, log = run_check(bad)
    want = {("fuel_tank", "root"), ("fuel_tank", "bounds"), ("battery", "colour"), ("fin", "texture"),
            ("motor", "files"), ("stray", "files")}
    check("each fault put into a copy fails its own rows alone, exit 1", code == 1 and failed == want, log[-1500:])
    check("the parts beside a missing one are still checked", "22 parts, 128 rows, 6 failed" in log, log[-300:])

    code, failed, log = run_check(None, MK_BLENDER=str(tmp / "no-blender"))
    check("without Blender, exit 2", code == 2 and "Blender did not run" in log, f"{code} {log[-600:]}")
    for label, spoil in (("that is not one", lambda p: p.write_bytes(b"not a glb")),
                         ("whose geometry is cut off", lambda p: cut(p)),
                         ("without geometry", lambda p: write_glb(p, {
                             "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
                             "nodes": [{"name": "empty"}]}, b""))):
        folder = tmp / f"unreadable-{label.replace(' ', '-')}"
        shutil.copytree(PARTS, folder)
        spoil(folder / "rim.glb")
        code, failed, log = run_check(folder)
        check(f"for a glb {label}, exit 2 naming it", code == 2 and "cannot measure" in log and "rim.glb" in log,
              f"{code} {log[-600:]}")
    for label, text in (("no manifest", None), ("a manifest that is not JSON", "{"), ("a manifest without parts", "{}"),
                        ("a manifest that lists no parts", '{"parts": {}}')):
        folder = tmp / f"manifest-{label.replace(' ', '-')}"
        folder.mkdir()
        if text is not None:
            (folder / "manifest.json").write_text(text)
        code, failed, log = run_check(folder)
        check(f"for {label}, exit 2", code == 2 and "manifest.json" in log, f"{code} {log[-600:]}")


def cut(path):
    """Leave a glb whose accessors reach past the end of its data."""
    def change(gltf, data):
        del data[64:]
        for view in gltf["bufferViews"]:
            view.update(byteOffset=0, byteLength=64)
        gltf["images"], gltf["textures"], gltf["materials"] = [], [], []
        for prim in gltf["meshes"][0]["primitives"]:
            prim.pop("material", None)
    rewrite(path, change)


def test_shipped():
    measured = check_parts.measure(PARTS)
    seen = failing({**MANIFEST, "texture_size": 256}, measured)
    check("a manifest that states 256 px fails texture for the 22 shipped parts, and nothing else",
          seen == {(p, "texture") for p in MANIFEST["parts"]} and len(seen) == 22, str(sorted(seen)))
    gltf, rest = read_glb(PARTS / "tablet.glb")
    index = gltf["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"]
    view = gltf["bufferViews"][gltf["images"][gltf["textures"][index]["source"]]["bufferView"]]
    start = 8 + view.get("byteOffset", 0)
    image = Image.open(io.BytesIO(rest[start:start + view["byteLength"]])).convert("RGB")
    plain = image.crop([round(v * 512) for v in PLAIN])
    brightest = max(high for _, high in plain.getextrema())
    check("the plain patch of the tablet's map is dark", image.size == (512, 512) and brightest <= 40,
          f"{image.size}, {brightest}")


def main():
    with tempfile.TemporaryDirectory(prefix="mk-check-") as t:
        tmp = Path(t)
        test_rows()
        test_measure(tmp)
        test_skin(tmp, test_geometry(tmp))
        test_command(tmp)
        test_shipped()
    print(f"{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
