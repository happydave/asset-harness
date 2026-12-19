#!/usr/bin/env python3
"""Check the kit's glbs against their manifest: where each part sits, its size, loose pieces, maps and colours.

  python3 mechanical-kit/prototypes/check_parts.py [DIR]      # DIR holds manifest.json; default parts/

Prints each failed row with its value and limit. Exit 0: every row passes; 1: a row fails; 2: the parts could
not be measured. Needs Blender (MK_BLENDER, default ~/blender-5.2/blender).
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from name_part_roots import read_glb

HERE = Path(__file__).resolve().parent
BOUNDS_TOL = 0.0005   # metres
COLOUR_TOL = 1e-4     # linear
WHITE = [1.0, 1.0, 1.0, 1.0]
IDENTITY = {"translation": [0, 0, 0], "rotation": [0, 0, 0, 1], "scale": [1, 1, 1],
            "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]}


class Unmeasurable(Exception):
    pass


def near(got, want, tol):
    """Whether two lists of numbers agree; a NaN, or anything that is not such a list, does not."""
    return (isinstance(got, list) and isinstance(want, list) and len(got) == len(want)
            and all(type(v) in (int, float) for v in got + want)
            and all(abs(g - w) <= tol for g, w in zip(got, want)))


def rows(manifest, measured):
    """[{part, row, pass, value, limit}]. `measured` is what `measure` returns: the folder's glbs by file name."""
    parts = manifest["parts"]
    out = []

    def row(part, name, ok, value, limit):
        out.append({"part": part, "row": name, "pass": bool(ok), "value": value, "limit": limit})

    stated = {entry["file"] for entry in parts.values()}
    for name in sorted(set(measured) - stated):
        row(Path(name).stem, "files", False, "a glb", "only files in the manifest")
    for part, entry in parts.items():
        m = measured.get(entry["file"])
        row(part, "files", m, "present" if m else "missing", "present")
        if not m:
            continue

        moved = [{k: v for k, v in root.items() if not near(v, IDENTITY[k], 1e-6)} for root in m["roots"]]
        row(part, "root", moved == [{}], moved, "one root, not moved, turned or scaled")

        want = entry.get("bounds_m")
        want = want if isinstance(want, dict) else {}
        row(part, "bounds", all(near(m["bounds"][k], want.get(k), BOUNDS_TOL) for k in ("min", "max")),
            {k: [round(v, 4) for v in m["bounds"][k]] for k in ("min", "max")},
            f"{want or 'bounds_m, which is not stated'} +/- {BOUNDS_TOL}")

        row(part, "pieces", m["groups"] == 1, f"{m['groups']} groups", "1: no piece apart from the others")

        size = manifest.get("texture_size")
        if entry.get("embedded_maps") == []:
            row(part, "texture", not m["images"], m["images"], "none, as embedded_maps states")
        else:
            row(part, "texture", m["images"] and all(i == [size, size] for i in m["images"]), m["images"],
                f"one or more, each {size} px square")

        colours = {s["node"]: s.get("base_color_factor", WHITE) for s in entry.get("subparts", [])}
        wrong = {name: factors for name, factors in m["factors"].items()
                 if not all(near(f, colours.get(name, WHITE), COLOUR_TOL) for f in factors)}
        absent = sorted(set(colours) - set(m["factors"]))
        row(part, "colour", not wrong and not absent, {**wrong, **{n: "no such piece" for n in absent}},
            {n: colours.get(n, WHITE) for n in [*wrong, *absent]})
    return out


def read_json_side(path):
    """What the JSON chunk and the image headers say: roots' transforms, image sizes, colour factors by piece."""
    gltf, rest = read_glb(path)
    images = []
    for image in gltf.get("images", []):
        start = 8 + gltf["bufferViews"][image["bufferView"]].get("byteOffset", 0)    # past the chunk's own header
        head = rest[start:start + 24]
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("an image is not a PNG")
        images.append(list(struct.unpack(">II", head[16:24])))
    factors = {}
    for piece in gltf["nodes"]:
        if "mesh" in piece:
            materials = [gltf["materials"][p["material"]] if "material" in p else {}
                         for p in gltf["meshes"][piece["mesh"]]["primitives"]]
            factors[piece.get("name")] = [m.get("pbrMetallicRoughness", {}).get("baseColorFactor", WHITE)
                                          for m in materials]
    roots = [gltf["nodes"][i] for scene in gltf["scenes"] for i in scene["nodes"]]
    return {"roots": [{k: r[k] for k in IDENTITY if k in r} for r in roots], "images": images, "factors": factors}


def measure(folder):
    """{file name: measurements} of each glb in the folder."""
    files = sorted(Path(folder).glob("*.glb"))
    result = {}
    for path in files:
        try:
            result[path.name] = read_json_side(path)
        except (OSError, ValueError, LookupError, TypeError, struct.error) as e:
            raise Unmeasurable(f"cannot measure {path}: {e!r}") from e
    if not files:
        return result
    blender = os.environ.get("MK_BLENDER") or str(Path.home() / "blender-5.2" / "blender")
    with tempfile.TemporaryDirectory(prefix="mk-check-") as t:
        out = Path(t) / "measured.json"
        try:
            p = subprocess.run([blender, "--background", "--python-exit-code", "1", "--python",
                                str(HERE / "blender_measure_parts.py"), "--", str(out), *map(str, files)],
                               capture_output=True, text=True, timeout=600)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Unmeasurable(f"Blender did not run: {e}") from e
        if p.returncode or not out.exists():
            raise Unmeasurable(f"Blender failed, exit {p.returncode}:\n{(p.stdout + p.stderr)[-1500:]}")
        for name, m in json.loads(out.read_text()).items():
            result[Path(name).name].update(m)
    return result


def main(argv):
    folder = Path(argv[0]) if argv else HERE.parent / "parts"
    try:
        manifest = json.loads((folder / "manifest.json").read_text())
        if not manifest["parts"]:
            raise ValueError("it lists no parts")
        measured = measure(folder)
        checked = rows(manifest, measured)
    except Unmeasurable as e:
        print(e, file=sys.stderr)
        return 2
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as e:
        print(f"cannot read {folder / 'manifest.json'}: {e!r}", file=sys.stderr)
        return 2
    failed = [r for r in checked if not r["pass"]]
    for r in failed:
        print(f"FAIL {r['part']} {r['row']}: {r['value']}, limit {r['limit']}")
    print(f"{len(manifest['parts'])} parts, {len(checked)} rows, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
