#!/usr/bin/env python3
"""Tests for relief_rays.py, plain `python3 test_relief_rays.py`. Needs numpy. The meshes are written here."""
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SIDE = 64


def relief(damage=lambda points: None):
    """A hilly SIDE x SIDE relief, as MoGePointMapToMesh lays it out."""
    row, column = (g.ravel() for g in np.mgrid[:SIDE, :SIDE])
    depth = 3 + np.sin(row / 5) + np.cos(column / 7)
    u, v = (column + 0.5) / SIDE - 0.5, (row + 0.5) / SIDE - 0.5
    points = np.stack([1.2 * u * depth, -1.2 * v * depth, -depth], 1)
    damage(points)
    return points.astype("<f4"), np.stack([column, row], 1).astype("<f4") / (SIDE - 1)


def write(path, points, uv):
    blobs = points.tobytes(), uv.tobytes()
    doc = {"meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}}]}],
           "accessors": [{"bufferView": i, "componentType": 5126, "count": len(points), "type": t}
                         for i, t in enumerate(("VEC3", "VEC2"))],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(blobs[0])},
                           {"buffer": 0, "byteOffset": len(blobs[0]), "byteLength": len(blobs[1])}]}
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    body = b"".join(blobs)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(body)) + struct.pack("<II", len(text), 0x4E4F534A)
                     + text + struct.pack("<II", len(body), 0x004E4942) + body)


def report(damage=lambda points: None):
    with tempfile.TemporaryDirectory() as folder:
        write(Path(folder) / "m.glb", *relief(damage))
        done = subprocess.run([sys.executable, str(HERE / "relief_rays.py"), str(SIDE), folder + "/m.glb"],
                              capture_output=True, text=True, check=True)
    return done.stdout.splitlines()[-1].split("\t")


def lower_half(points):
    points[2048:] = np.random.default_rng(1).normal(size=(2048, 3))


def one(points):
    points[3000, 0] += 0.01


def turned(points):
    points[2500] *= -1


FAILS = 0
for name, damage, want in (
        ("a right relief has none off", lambda points: None, ["4096", "0", "0", "-", "4095"]),
        ("a spoilt lower half starts at its first pixel", lower_half, ["4096", "2048", None, "2048", "2047"]),
        ("one moved vertex is found", one, ["4096", "1", "0", "3000", "4095"]),
        ("a point behind the camera, still on its ray, is counted by its sign", turned, ["4096", "0", "1", "-", "4095"])):
    got = report(damage)
    ok = all(w is None or w == g for w, g in zip(want, got[1:], strict=True))
    FAILS += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f" {got}"))
print(f"{FAILS} failed" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
