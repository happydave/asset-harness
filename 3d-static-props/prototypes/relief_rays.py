#!/usr/bin/env python3
"""Whether a MoGe relief's points lie on their own pixels' rays (WI 3334). CPU only, needs numpy.

    relief_rays.py SIDE MESH.glb ...

MoGe's last product turns each pixel and its depth into a point, so in a right mesh x/z is a straight line across the
image and y/z one down it. SIDE is the width and height of the square image. The slope is fitted to the mesh's first
2,000 vertices, through the image's centre, and a vertex is off when it lies more than 1e-3 from its ray. Prints the
vertices, those off, those with the wrong sign of depth, the first pixel off and the last one on, counted along the rows.
"""
import json
import struct
import sys

import numpy as np

TYPES = {5126: np.float32}
WIDTHS = {"VEC2": 2, "VEC3": 3}


def attributes(path):
    """POSITION and TEXCOORD_0 of the first primitive, tightly packed or not."""
    data = open(path, "rb").read()
    magic, _, _, size, kind = struct.unpack_from("<IIIII", data)
    if magic != 0x46546C67 or kind != 0x4E4F534A:
        sys.exit(f"{path} is not a binary glTF")
    doc, start = json.loads(data[20:20 + size]), 20 + size + 8
    out = []
    for name in ("POSITION", "TEXCOORD_0"):
        accessor = doc["accessors"][doc["meshes"][0]["primitives"][0]["attributes"][name]]
        view = doc["bufferViews"][accessor["bufferView"]]
        width, dtype = WIDTHS[accessor["type"]], TYPES[accessor["componentType"]]
        step = view.get("byteStride", 4 * width)
        offset = start + view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        out.append(np.ndarray((accessor["count"], width), dtype, data, offset, (step, 4)).astype(np.float64))
    return out


def off_ray(points, uv):
    """Each vertex's distance from its ray, the larger of the two axes."""
    with np.errstate(all="ignore"):
        slope = points[:, :2] / -points[:, 2:]
        across = uv - 0.5
        a = np.polyfit(across[:2000, 0], slope[:2000, 0], 1)[0]
        off = np.abs(slope - np.stack([a * across[:, 0], -a * across[:, 1]], 1)).max(1)
    return np.where(np.isfinite(off), off, np.inf)


def main():
    side = int(sys.argv[1])
    print("mesh", "vertices", "off their ray", "wrong sign of depth", "first pixel off", "last pixel on", sep="\t")
    for path in sys.argv[2:]:
        points, uv = attributes(path)
        off = off_ray(points, uv) > 1e-3
        column, row = np.rint(uv * (side - 1)).astype(int).T
        pixel = row * side + column
        print(path.rsplit("/", 1)[-1], len(points), int(off.sum()), int((points[:, 2] > 0).sum()),
              pixel[off].min() if off.any() else "-", pixel[~off].max() if not off.all() else "-", sep="\t")


if __name__ == "__main__":
    main()
