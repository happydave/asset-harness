#!/usr/bin/env python3
"""Check a textured GLB: no NaN or inf in a float attribute, texture coordinates, and the four texture maps.

    glb_textures.py FILE.glb ...     exit 1 if any file fails
"""
import json
import struct
import sys

import numpy as np

WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
failed = False
for path in sys.argv[1:]:
    data = open(path, "rb").read()
    assert data[:4] == b"glTF", path
    size = struct.unpack("<I", data[12:16])[0]
    doc = json.loads(data[20:20 + size])
    blob = data[20 + size + 8:]
    why, info = [], {}
    for mesh in doc["meshes"]:
        for prim in mesh["primitives"]:
            for name, index in prim["attributes"].items():
                acc = doc["accessors"][index]
                view = doc["bufferViews"][acc["bufferView"]]
                info[name] = acc["count"]
                if acc["componentType"] != 5126:
                    continue
                assert "byteStride" not in view or view["byteStride"] == 4 * WIDTH[acc["type"]]
                start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
                values = np.frombuffer(blob, "<f4", acc["count"] * WIDTH[acc["type"]], start)
                bad = int((~np.isfinite(values)).sum())
                if bad:
                    why.append(f"{name}: {bad} non-finite")
            info["triangles"] = doc["accessors"][prim["indices"]]["count"] // 3
            if "TEXCOORD_0" not in prim["attributes"]:
                why.append("no texture coordinates")
            material = doc.get("materials", [{}])[prim.get("material", 0)] if "material" in prim else {}
            pbr = material.get("pbrMetallicRoughness", {})
            maps = {"base colour": pbr.get("baseColorTexture"), "metallic-roughness": pbr.get("metallicRoughnessTexture"),
                    "occlusion": material.get("occlusionTexture"), "normal": material.get("normalTexture")}
            for name, ref in maps.items():
                if ref is None:
                    why.append(f"no {name} map")
                    continue
                image = doc["images"][doc["textures"][ref["index"]]["source"]]
                view = doc["bufferViews"][image["bufferView"]]
                info[name] = f"{image['mimeType']} {view['byteLength']} B"
    failed |= bool(why)
    print(f"{'FAIL' if why else 'ok'} {path.rsplit('/', 1)[-1]}: {'; '.join(why) or 'all checks'} | {info}")
sys.exit(failed)
