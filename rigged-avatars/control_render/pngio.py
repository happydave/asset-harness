"""Minimal PNG writer for exact pixel values: 8-bit RGB and 16-bit grey, standard library and NumPy only.

Blender's Python has no Pillow, and saving through Blender's image API applies colour management; this writes the
array's integers unchanged. Rows are written top-down, as the array holds them.
"""
import struct
import zlib

import numpy as np


def _chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def write_png(path, array):
    """(H, W, 3) uint8 -> 8-bit RGB; (H, W) uint16 -> 16-bit greyscale."""
    a = np.asarray(array)
    if a.ndim == 3 and a.shape[2] == 3 and a.dtype == np.uint8:
        depth, colour, raw = 8, 2, a
    elif a.ndim == 2 and a.dtype == np.uint16:
        depth, colour, raw = 16, 0, a.astype(">u2")
    else:
        raise ValueError(f"unsupported array {a.shape} {a.dtype}: use (H, W, 3) uint8 or (H, W) uint16")
    h, w = a.shape[:2]
    rows = raw.reshape(h, -1).view(np.uint8).reshape(h, -1)
    data = np.concatenate([np.zeros((h, 1), np.uint8), rows], axis=1).tobytes()   # filter byte 0 per row
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, colour, 0, 0, 0)))
        f.write(_chunk(b"IDAT", zlib.compress(data, 6)))
        f.write(_chunk(b"IEND", b""))
