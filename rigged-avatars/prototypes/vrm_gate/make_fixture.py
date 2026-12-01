#!/usr/bin/env python3
"""Write a small copy of an exported VRM for the gate's test suite.

    python3 make_fixture.py IN.vrm OUT.vrm [--drop-normals]

The VRM exporter writes every morph target densely: one delta per vertex for every shape, almost all of
them zero. This copy stores each target's POSITION and NORMAL deltas as sparse accessors holding only the
vertices that change, with equal values, so the file reads and renders as the export does. It is not
bit-exact: the exporter writes most unmoved deltas as -0.0, which the copy leaves out, so they read back as
+0.0. Keeping them would keep the file dense. Everything else is copied unchanged, and the buffer is
rewritten without the views nothing refers to any more. `--drop-normals` also discards the normal deltas,
which no contract row reads but which change how a shape shades, and so the consumer stage's pixel counts.

The script refuses an input it cannot copy safely: an extension outside KNOWN_EXTENSIONS, which might
refer to accessors it does not remap, or a morph attribute other than POSITION and NORMAL. It re-reads
the copy before reporting success. Every morph delta it kept must equal the input's. Every other accessor
and every image must read back identically, and so must the document outside its accessors, buffers,
and morph targets.
"""
import argparse
import struct
from copy import deepcopy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from glb import Glb  # noqa: E402
from mutate import Draft, would_overwrite_input  # noqa: E402

FLOAT = 5126
UINT32 = 5125
# extensions known to refer to no accessor and no bufferView beyond what _view_refs finds
KNOWN_EXTENSIONS = {"VRM", "VRMC_vrm", "VRMC_springBone", "VRMC_node_constraint", "VRMC_materials_mtoon",
                    "KHR_materials_unlit", "KHR_materials_emissive_strength", "KHR_texture_transform"}


def _sparse(values, count):
    """Index and value bytes of the non-zero VEC3 elements of a flat float list."""
    idx, val = [], []
    for i in range(count):
        v = values[3 * i:3 * i + 3]
        if v[0] or v[1] or v[2]:
            idx.append(i)
            val.extend(v)
    return idx, struct.pack(f"<{len(idx)}I", *idx), struct.pack(f"<{len(val)}f", *val)


def _accessor_refs(doc):
    """Every (container, key) that holds an accessor index, for remapping after accessors are dropped."""
    for mesh in doc.get("meshes", []):
        for prim in mesh["primitives"]:
            for k in prim["attributes"]:
                yield prim["attributes"], k
            if "indices" in prim:
                yield prim, "indices"
            for target in prim.get("targets", []):
                for k in target:
                    yield target, k
    for skin in doc.get("skins", []):
        if "inverseBindMatrices" in skin:
            yield skin, "inverseBindMatrices"
    for anim in doc.get("animations", []):
        for sampler in anim["samplers"]:
            yield sampler, "input"
            yield sampler, "output"


def _view_refs(node):
    """Every dict in the document that holds a `bufferView` key."""
    if isinstance(node, dict):
        if "bufferView" in node:
            yield node
        for v in node.values():
            yield from _view_refs(v)
    elif isinstance(node, list):
        for v in node:
            yield from _view_refs(v)


def make_fixture(src, dst, drop_normals=False):
    if would_overwrite_input(src, dst):
        raise SystemExit("refusing to write over the input")
    original = Glb.load(src)
    d = Draft(src)
    doc = d.json
    morph = ("POSITION",) if drop_normals else ("POSITION", "NORMAL")
    unknown = set(doc.get("extensionsUsed", [])) - KNOWN_EXTENSIONS
    if unknown:
        raise SystemExit(f"refusing: extensions this script does not know how to remap: {sorted(unknown)}")

    # 1. dense targets -> sparse, on new views appended to the buffer
    for mesh in doc["meshes"]:
        for prim in mesh["primitives"]:
            for target in prim.get("targets", []):
                for attribute in list(target):
                    if attribute == "NORMAL" and drop_normals:
                        del target[attribute]
                        continue
                    if attribute not in morph:
                        raise SystemExit(f"refusing: morph attribute {attribute} would be lost")
                    old = doc["accessors"][target[attribute]]
                    if old.get("componentType") != FLOAT or old.get("type") != "VEC3":
                        raise SystemExit(f"morph {attribute} accessor is not float VEC3")
                    count = old["count"]
                    idx, idx_bytes, val_bytes = _sparse(original.accessor(target[attribute]), count)
                    acc = {"componentType": FLOAT, "count": count, "type": "VEC3"}
                    for k in ("min", "max", "name"):
                        if k in old:
                            acc[k] = old[k]
                    if idx:
                        acc["sparse"] = {"count": len(idx),
                                         "indices": {"bufferView": d.append_bin(idx_bytes), "componentType": UINT32},
                                         "values": {"bufferView": d.append_bin(val_bytes)}}
                    doc["accessors"].append(acc)
                    target[attribute] = len(doc["accessors"]) - 1

    # 2. drop accessors nothing refers to, then views nothing refers to, and rebuild the buffer
    used = sorted({c[k] for c, k in _accessor_refs(doc)})
    remap = {old: new for new, old in enumerate(used)}
    old_index = {new: old for old, new in remap.items()}
    for c, k in list(_accessor_refs(doc)):
        c[k] = remap[c[k]]
    doc["accessors"] = [doc["accessors"][i] for i in used]

    refs = list(_view_refs({k: v for k, v in doc.items() if k != "bufferViews"}))
    views = sorted({r["bufferView"] for r in refs})
    out = bytearray()
    new_views = []
    for v in views:
        view = dict(doc["bufferViews"][v])
        start = view.get("byteOffset", 0)
        chunk = d.bin[start:start + view["byteLength"]]
        while len(out) % 4:
            out.append(0)
        view["byteOffset"] = len(out)
        out += chunk
        new_views.append(view)
    vmap = {old: new for new, old in enumerate(views)}
    for r in refs:
        r["bufferView"] = vmap[r["bufferView"]]
    doc["bufferViews"] = new_views
    d.bin = out
    d.write(dst)

    # 3. re-read and compare
    copy = Glb.load(dst)
    for new, old in old_index.items():
        # accessors past the input's count are the new sparse targets, compared below
        if old < len(original.json["accessors"]) and list(copy.accessor(new)) != list(original.accessor(old)):
            raise SystemExit(f"accessor {new} does not read back as its source {old}")
    for m, (mo, mc) in enumerate(zip(original.json["meshes"], copy.json["meshes"])):
        for p, (po, pc) in enumerate(zip(mo["primitives"], mc["primitives"])):
            for t, (to, tc) in enumerate(zip(po.get("targets", []), pc.get("targets", []))):
                for attribute in morph:
                    if attribute in to and list(original.accessor(to[attribute])) != list(copy.accessor(tc[attribute])):
                        raise SystemExit(f"mesh {m} primitive {p} target {t} {attribute} differs from the input")
                if set(tc) != {a for a in to if a in morph}:
                    raise SystemExit(f"mesh {m} primitive {p} target {t} has attributes {sorted(tc)}")
    for i, (io, ic) in enumerate(zip(original.json.get("images", []), copy.json.get("images", []))):
        if "bufferView" in io and original._view_bytes(io["bufferView"])[0] != copy._view_bytes(ic["bufferView"])[0]:
            raise SystemExit(f"image {i} differs from the input")
    if _outside_buffers(original.json) != _outside_buffers(copy.json):
        raise SystemExit("the document outside accessors, buffers and morph targets differs from the input")
    return dst


def _outside_buffers(doc):
    """The document without what make_fixture rewrites: accessors, buffers, views and their indices."""
    doc = deepcopy(doc)
    for k in ("accessors", "bufferViews", "buffers"):
        doc.pop(k, None)
    for mesh in doc.get("meshes", []):
        for prim in mesh["primitives"]:
            prim.pop("targets", None)
            prim["attributes"] = sorted(prim["attributes"])
            prim.pop("indices", None)
    for skin in doc.get("skins", []):
        skin.pop("inverseBindMatrices", None)
    for image in doc.get("images", []):
        image.pop("bufferView", None)
    return doc


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--drop-normals", action="store_true")
    args = ap.parse_args()
    out = make_fixture(args.src, args.dst, args.drop_normals)
    print(f"{out}: {Path(out).stat().st_size / 1e6:.1f} MB from {Path(args.src).stat().st_size / 1e6:.1f} MB")
