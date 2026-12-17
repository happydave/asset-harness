#!/usr/bin/env python3
"""mesh_folds.py on shapes whose answer is known. Needs numpy: run it in the lane's image."""
import json
import os
import struct
import tempfile

import numpy as np

from mesh_folds import folds, load

QUADS = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
CORNERS = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], "f4")
CUBE = np.array([t for a, b, c, d in QUADS for t in ((a, b, c), (a, c, d))])


def check(name, got, want):
    assert got == want, f"{name}: {got} != {want}"
    print("ok", name)


def rounded(result):
    n, share, *rest = result
    return n, [round(v, 3) for v in share.values()], *rest


# 18 edges: 12 turn by 90 degrees, 6 are the flat diagonals.
cube = (12, [66.667, 66.667, 0.0], 0, 0, 0)
check("cube", rounded(folds(CORNERS, CUBE)), cube)
check("cube split at every corner", rounded(folds(CORNERS[CUBE.ravel()], np.arange(36).reshape(-1, 3))), cube)
check("open cube", rounded(folds(CORNERS, CUBE[1:]))[2:], (0, 3, 0))

flipped = CUBE.copy()
flipped[0] = flipped[0][::-1]
n, share, against, opened, crowded = folds(CORNERS, flipped)
check("one triangle wound the other way", (against, opened, crowded, share[120]), (3, 0, 0, 0.0))

flap = np.array([[0, 0, 0], [1, 0, 0], [0.5, 1, 0], [0.5, 1, 0.2]], "f4")
check("a surface folded back on itself", rounded(folds(flap, np.array([[0, 1, 2], [1, 0, 3]]))), (2, [100.0] * 3, 0, 4, 0))
fin = np.vstack([flap, [[0.5, -1, 0]]])
check("three triangles on one edge", folds(fin, np.array([[0, 1, 2], [1, 0, 3], [1, 0, 4], [0, 1, 4]]))[4] > 0, True)

for kind, code in (("<u2", 5123), ("<u4", 5125)):
    index = CUBE.astype(kind).tobytes()
    doc = {"meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3"},
                         {"bufferView": 1, "componentType": code, "count": 36, "type": "SCALAR"}],
           "bufferViews": [{"buffer": 0, "byteOffset": 0}, {"buffer": 0, "byteOffset": 96}]}
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    blob = CORNERS.tobytes() + index
    with tempfile.NamedTemporaryFile(suffix=".glb", delete=False) as f:
        f.write(b"glTF" + struct.pack("<II", 2, 28 + len(text) + len(blob)) + struct.pack("<I4s", len(text), b"JSON") + text
                + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    check(f"read from a GLB, {kind} indices", rounded(folds(*load(f.name))), cube)
    os.unlink(f.name)
