#!/usr/bin/env python3
"""How rough a GLB's surface is, to compare meshes of one object at about the same triangle count.

    mesh_folds.py FILE.glb ...

Vertices are welded by position first, since a textured GLB splits them along its UV seams. For each file it prints the
share of edge length between two triangles where the surface turns by more than 30, 60 and 120 degrees, so that many tiny
edges do not outweigh a long one. Edges whose two triangles are wound against each other have no meaningful angle: they
are left out and counted on their own. So are the open edges (one triangle) and the crowded ones (three or more). Holes,
thin walls and real fine detail also turn sharply. Needs numpy; one mesh primitive per file.
"""
import json
import struct
import sys

import numpy as np

INDEX = {5123: "<u2", 5125: "<u4"}


def load(path):
    data = open(path, "rb").read()
    assert data[:4] == b"glTF", path
    size = struct.unpack("<I", data[12:16])[0]
    doc, blob = json.loads(data[20:20 + size]), data[28 + size:]

    def read(index, dtype, width):
        acc = doc["accessors"][index]
        view = doc["bufferViews"][acc["bufferView"]]
        assert "byteStride" not in view or view["byteStride"] == np.dtype(dtype).itemsize * width
        start = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        return np.frombuffer(blob, dtype, acc["count"] * width, start).reshape(-1, width)

    (prim,) = [p for mesh in doc["meshes"] for p in mesh["primitives"]]
    kind = INDEX[doc["accessors"][prim["indices"]]["componentType"]]
    return read(prim["attributes"]["POSITION"], "<f4", 3).astype("f8"), read(prim["indices"], kind, 1).reshape(-1, 3)


def folds(pos, tri):
    points, weld = np.unique(pos, axis=0, return_inverse=True)
    tri = weld.ravel()[tri]
    normal = np.cross(points[tri[:, 1]] - points[tri[:, 0]], points[tri[:, 2]] - points[tri[:, 0]])
    length = np.linalg.norm(normal, axis=1)
    tri, normal = tri[length > 0], normal[length > 0] / length[length > 0, None]
    edge = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]).astype("i8")
    face = np.tile(np.arange(len(tri)), 3)
    forward = edge[:, 0] < edge[:, 1]
    key = edge.min(1) * len(points) + edge.max(1)
    order = np.argsort(key, kind="stable")
    key, face, forward, edge = key[order], face[order], forward[order], edge[order]
    _, first, count = np.unique(key, return_index=True, return_counts=True)
    pair = first[count == 2]
    agree = forward[pair] != forward[pair + 1]
    pair = pair[agree]
    angle = np.degrees(np.arccos(np.clip((normal[face[pair]] * normal[face[pair + 1]]).sum(1), -1, 1)))
    size = np.linalg.norm(points[edge[pair, 0]] - points[edge[pair, 1]], axis=1)
    share = {t: 100 * size[angle > t].sum() / size.sum() for t in (30, 60, 120)}
    return len(tri), share, int((~agree).sum()), int((count == 1).sum()), int((count > 2).sum())


if __name__ == "__main__":
    print("file", "triangles", ">30 %", ">60 %", ">120 %", "wound against", "open", "crowded", sep="\t")
    for path in sys.argv[1:]:
        n, share, against, opened, crowded = folds(*load(path))
        print(path.split("/")[-1], n, *(f"{v:.3f}" for v in share.values()), against, opened, crowded, sep="\t")
