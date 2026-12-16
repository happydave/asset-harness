#!/usr/bin/env python3
"""Name the root node of shipped part glbs after the part's ID (the file name with `-` for `_`), in place:

  python3 name_part_roots.py ../parts/antenna.glb ...

Only the name in the JSON chunk changes; the binary chunk (geometry, UVs, maps) is copied as it is. This is
for a part whose re-export would move its smart-projected UVs.
"""
import json
import struct
import sys
from pathlib import Path


def read_glb(path):
    """Return (JSON object, every byte after the JSON chunk)."""
    data = Path(path).read_bytes()
    magic, version, length = struct.unpack_from("<4sII", data)
    size, kind = struct.unpack_from("<I4s", data, 12)
    if magic != b"glTF" or version != 2 or length != len(data) or kind != b"JSON":
        raise ValueError(f"{path}: not a glTF 2.0 binary")
    return json.loads(data[20:20 + size]), data[20 + size:]


def root_node(gltf, path):
    roots = [n for scene in gltf["scenes"] for n in scene["nodes"]]
    if len(roots) != 1:
        raise ValueError(f"{path}: {len(roots)} root nodes, expected 1")
    return gltf["nodes"][roots[0]]


def name_root(path):
    """Returns True when the file was rewritten, False when its root already had the name."""
    path = Path(path)
    gltf, rest = read_glb(path)
    root, want = root_node(gltf, path), path.stem.replace("_", "-")
    if root.get("name") == want:
        return False
    root["name"] = want
    text = json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(text) + len(rest)) +
                     struct.pack("<I4s", len(text), b"JSON") + text + rest)
    return True


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(("named" if name_root(arg) else "already named"), arg)
