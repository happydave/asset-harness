#!/usr/bin/env python3
"""Rebuild the kit with its own scripts and compare each shipped part with the result, by content.

  python3 mechanical-kit/prototypes/compare_parts.py [DIR]             # DIR holds the shipped glbs; default parts/
  python3 mechanical-kit/prototypes/compare_parts.py --mech [DIR]      # the labour-frame parts; default parts-mech/

Builds into a temporary folder and only reads DIR. Prints each difference with its part. Exit 0: the parts are what the scripts
build; 1: a part differs; 2: not run, because DIR is not there or the kit could not be rebuilt. Needs Blender, in the version below
(MK_BLENDER, default ~/blender-5.2/blender), and the git-ignored maps (MK_MATERIALS, default materials/ here). The labour-frame parts have no
maps and need none. Their mounts come from parts-mech/mounts.json, whatever DIR is.
"""
import collections
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from name_part_roots import read_glb

HERE = Path(__file__).resolve().parent
# The pin's `rebuilt` digest and DISH_STARTS in blender_parts.py were measured on this version.
BLENDER_VERSION = "5.2.6"
# Parts whose UVs the scripts cannot rebuild. `shipped` is the digest of the file's UVs and `rebuilt` of a rebuild's, so that
# a hand edit and a change to the scripts both show.
PINNED = {
    "antenna": {
        "shipped": "14e0e62080d4bfb647fa8bb263dcbedabe76a3cf555f333e1d2f9c9893077b7d",
        "rebuilt": "305705343c79265c9d2429d4a9c3d6a32b383442ea7b5af1b31afff1d0dbd73f",
        "exporter": "Khronos glTF Blender I/O v4.0.44",
        "why": "Blender 5.2 does not give the smart-project layout of 4.0",
        "until": "it is next exported for another reason",
    },
}
COMPONENTS = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
TIMEOUT = 600     # seconds, for each run of Blender
UNREADABLE = (OSError, ValueError, LookupError, TypeError, AttributeError, struct.error)     # what a broken glb raises
WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


class NotRun(Exception):
    pass


def read_part(path):
    """What a glb holds, free of the order of its vertices and triangles and of its indices into itself."""
    gltf, rest = read_glb(path)
    data = rest[8:]     # past the chunk's own header
    if len(gltf["buffers"]) != 1 or "uri" in gltf["buffers"][0] or any("sparse" in a for a in gltf["accessors"]):
        raise ValueError("data outside the file's own chunk, or a sparse accessor: neither is read here")

    def view(i):
        v = gltf["bufferViews"][i]
        start = v.get("byteOffset", 0)
        return data[start:start + v["byteLength"]], v.get("byteStride")

    def elements(i):
        a = gltf["accessors"][i]
        raw, stride = view(a["bufferView"])
        form = "<" + COMPONENTS[a["componentType"]] * WIDTHS[a["type"]]
        step, start = stride or struct.calcsize(form), a.get("byteOffset", 0)
        # -0.0 + 0.0 is 0.0: the two are the same number in different bytes
        return [tuple(v + 0 for v in struct.unpack_from(form, raw, start + k * step)) for k in range(a["count"])]

    images = [(i.get("name"), i["mimeType"], hashlib.sha256(view(i["bufferView"])[0]).hexdigest()) for i in gltf.get("images", [])]

    def resolved(value):
        """A material with each texture's index replaced by its image's digest and its sampler."""
        if isinstance(value, list):
            return [resolved(v) for v in value]
        if not isinstance(value, dict):
            return value
        out = {k: resolved(v) for k, v in value.items()}
        if "index" in value:
            texture = dict(gltf["textures"][value["index"]])
            out["index"] = {"image": images[texture.pop("source")][2],
                            "sampler": gltf["samplers"][texture.pop("sampler")] if "sampler" in texture else None, **texture}
        return out

    nodes = gltf["nodes"]
    parents = {c: n.get("name") for n in nodes for c in n.get("children", [])}
    scenes = [{**s, "nodes": sorted(nodes[i].get("name") for i in s["nodes"])} for s in gltf["scenes"]]
    compared = ("accessors", "asset", "buffers", "bufferViews", "images", "materials", "meshes", "nodes", "samplers", "scenes", "textures")
    other = {k: v for k, v in gltf.items() if k not in compared}
    other["asset"] = {k: v for k, v in gltf["asset"].items() if k != "generator"}
    other["counts"] = {k: len(gltf.get(k, [])) for k in ("materials", "meshes", "samplers", "textures")}
    part = {"nodes": {"scenes": scenes, "other": other},
            "shape": {}, "vertices": {}, "uv": {}, "material": {}, "images": sorted(images, key=str)}
    for i, node in enumerate(nodes):
        name = node.get("name")
        if name in part["nodes"]:
            raise ValueError(f"two nodes are named {name!r}")
        part["nodes"][name] = {**{k: v for k, v in node.items() if k not in ("children", "mesh")}, "parent": parents.get(i)}
        if "mesh" not in node:
            continue
        mesh = gltf["meshes"][node["mesh"]]
        part["nodes"][name]["mesh"] = {k: v for k, v in mesh.items() if k != "primitives"}
        for k, prim in enumerate(mesh["primitives"]):
            piece = f"{name}/{k}" if k else name
            at = {key: elements(j) for key, j in prim["attributes"].items()}
            stated = {key: {k: v for k, v in gltf["accessors"][j].items() if k not in ("bufferView", "byteOffset")}
                      for key, j in prim["attributes"].items()}
            part["vertices"][piece] = {**stated, "other": {key: v for key, v in prim.items() if key not in ("attributes", "indices", "material")}}
            maps = sorted(key for key in at if key.startswith("TEXCOORD"))
            solid = list(zip(*(at[key] for key in sorted(at) if key not in maps)))
            flat = list(zip(*(at[key] for key in maps))) or [()] * len(solid)
            index = [j for j, in elements(prim["indices"])]
            shape, uv = collections.Counter(), collections.Counter()
            for t in range(0, len(index), 3):
                # the least whole turn: two corners may share their position and normal, so the least corner may not be one
                turns = [index[t + c:t + 3] + index[t:t + c] for c in range(3)]
                shape[min(tuple(solid[j] for j in three) for three in turns)] += 1
                uv[min(tuple((solid[j], flat[j]) for j in three) for three in turns)] += 1
            part["shape"][piece], part["uv"][piece] = shape, uv
            part["material"][piece] = resolved(gltf["materials"][prim["material"]]) if "material" in prim else None
    return part


def uv_digest(part):
    """A digest of a part's triangles with their UVs."""
    return hashlib.sha256(repr([(piece, sorted(uv.items())) for piece, uv in sorted(part["uv"].items())]).encode()).hexdigest()


def differing(a, b):
    """The keys whose values differ between two dicts, with a count where the values are counted triangles."""
    out = []
    for key in sorted(set(a) | set(b), key=str):
        x, y = a.get(key), b.get(key)
        if x == y:
            continue
        if isinstance(x or y, collections.Counter):
            x, y = x or collections.Counter(), y or collections.Counter()
            out.append(f"{key}: {sum((x - y).values())} of its {sum(x.values())} triangles are not in the rebuild, "
                       f"{sum((y - x).values())} of the rebuild's {sum(y.values())} are not in it")
        elif isinstance(x, dict) and isinstance(y, dict):
            out.append(f"{key}: " + ", ".join(f"{k} {x.get(k)!r}, rebuilt {y.get(k)!r}" for k in sorted(set(x) | set(y)) if x.get(k) != y.get(k)))
        else:
            out.append(f"{key}: {x!r}, rebuilt {y!r}")
    return out


def compare(shipped, built, pin=None):
    """[(row, what differs)] between two parts from `read_part`."""
    out = [(row, d) for row in ("nodes", "shape", "vertices", "material") for d in differing(shipped[row], built[row])]
    if shipped["images"] != built["images"]:
        out.append(("images", f"{[i[0] for i in shipped['images']]}, rebuilt {[i[0] for i in built['images']]}: the contents or the names differ"))
    if shipped["shape"] != built["shape"]:
        return out + [("uv", "not compared: the shape differs")]
    uv = differing(shipped["uv"], built["uv"])
    if not pin:
        return out + [("uv", d) for d in uv]
    if not uv:
        return out + [("pin", "out of date: the file has the rebuild's UVs; drop its entry from PINNED")]
    if uv_digest(shipped) != pin["shipped"]:
        out.append(("uv shipped", f"the file's UVs are not the pinned ones: {uv_digest(shipped)}"))
    if uv_digest(built) != pin["rebuilt"]:
        out.append(("uv rebuilt", f"the scripts no longer give the pinned UVs: {uv_digest(built)}"))
    return out


def check_version(blender, said):
    """Raises NotRun unless `said`, what `blender --version` printed, names the version that the parts are built with."""
    version = re.match(r"Blender (\S+)", said)
    if not version or version[1] != BLENDER_VERSION:
        raise NotRun(f"needs Blender {BLENDER_VERSION}; {blender} is {version[1] if version else repr(said[:80])}")


def rebuild(out, mounts=None):
    """Build and skin the kit under `out`, or build the labour-frame parts with the mounts in the file `mounts`; returns the folder of
    finished glbs."""
    blender = os.environ.get("MK_BLENDER") or str(Path.home() / "blender-5.2" / "blender")
    materials = Path(os.environ.get("MK_MATERIALS") or HERE / "materials")

    def run(*args):
        try:
            p = subprocess.run([blender, *map(str, args)], capture_output=True, text=True, errors="replace", timeout=TIMEOUT,
                               env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        except (OSError, subprocess.TimeoutExpired) as e:
            raise NotRun(f"Blender did not run: {e}") from e
        if p.returncode:
            raise NotRun(f"Blender failed, exit {p.returncode}:\n{(p.stdout + p.stderr)[-1500:]}")
        return p.stdout

    check_version(blender, run("--version"))
    if not mounts and not materials.is_dir():
        raise NotRun(f"no maps at {materials}; MK_MATERIALS names their folder")
    raw, done = Path(out) / "raw", Path(out) / ("raw" if mounts else "done")
    script = ("--background", "--python-exit-code", "1", "--python")
    builder = "blender_mech_parts.py" if mounts else "blender_parts.py"
    run(*script, HERE / builder, "--", "--out", raw, *(("--mounts", mounts) if mounts else ("--cell-size", "0.5")))
    if not mounts:
        run(*script, HERE / "blender_texture_parts.py", "--", "--in", raw, "--materials", materials, "--out", done)
    try:
        wanted = set(json.loads((raw / "manifest.json").read_text())["parts"])
    except (OSError, ValueError, LookupError) as e:
        raise NotRun(f"{builder} left no list of its parts: {e!r}") from e
    built = {p.stem for p in done.glob("*.glb")}
    if not built or built != wanted:
        raise NotRun(f"of {len(wanted)} parts built, {len(built)} were finished; not in both: {sorted(built ^ wanted)}")
    return done


def check(folder, done, pins=None):
    """{part: [(row, what differs)]} over the parts shipped in `folder` or built in `done`; `pins` defaults to PINNED."""
    pins = PINNED if pins is None else pins
    shipped, built = ({p.stem: p for p in sorted(Path(d).glob("*.glb"))} for d in (folder, done))
    out = {}
    for name in sorted(set(shipped) | set(built) | set(pins)):
        if name not in built:
            out[name] = [("files", "the scripts do not build it")] if name in shipped else []
            if name in pins:
                out[name].append(("pin", "out of date: the scripts do not build this part"))
            continue
        if name not in shipped:
            out[name] = [("files", "missing")]
            continue
        try:
            part = read_part(shipped[name])
        except UNREADABLE as e:
            out[name] = [("files", f"cannot be read: {e!r}")]
            continue
        try:
            rebuilt = read_part(built[name])
        except UNREADABLE as e:
            raise NotRun(f"the rebuilt {name} cannot be read: {e!r}") from e
        out[name] = compare(part, rebuilt, pins.get(name))
    return out


def main(argv):
    mech = "--mech" in argv
    argv = [a for a in argv if a != "--mech"]
    folder = Path(argv[0]) if argv else HERE.parent / ("parts-mech" if mech else "parts")
    pins = {} if mech else PINNED
    try:
        if not folder.is_dir():
            raise NotRun(f"no folder at {folder}")
        with tempfile.TemporaryDirectory(prefix="mk-compare-") as t:
            found = check(folder, rebuild(t, HERE.parent / "parts-mech" / "mounts.json") if mech else rebuild(t), pins)
    except (NotRun, OSError) as e:
        print(f"NOT RUN: {e}")
        return 2
    for part, differences in found.items():
        for row, what in differences:
            print(f"FAIL {part} {row}: {what}")
    for part, pin in pins.items():
        print(f"PINNED {part}: its UVs are held by digest, not rebuilt: {pin['why']}. "
              f"The file is from {pin['exporter']}; the pin goes when {pin['until']}.")
    failed = sum(map(bool, found.values()))
    print(f"{len(found)} parts compared with a rebuild by Blender {BLENDER_VERSION}, {failed} differ")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
