"""A contact sheet of a clip on the target skeleton: stick figures from the bone positions, front and
side, six frames across, with the ground line. Standard library only.

    python3 sheet.py CLIP.glb OUT.png [ANIMATION_NAME]
"""
import struct
import sys
import zlib

import motion
import target

CELL = 220
SCALE = 110.0  # pixels per metre
COLS = 6


def write_png(path, width, height, rows):
    raw = b"".join(b"\x00" + bytes(r) for r in rows)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n")
        fh.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        fh.write(chunk(b"IDAT", zlib.compress(raw, 9)))
        fh.write(chunk(b"IEND", b""))


def line(img, w, h, a, b, colour, thick=1):
    (x0, y0), (x1, y1) = a, b
    steps = int(max(abs(x1 - x0), abs(y1 - y0), 1))
    for s in range(steps + 1):
        x = round(x0 + (x1 - x0) * s / steps)
        y = round(y0 + (y1 - y0) * s / steps)
        for dx in range(-thick + 1, thick):
            for dy in range(-thick + 1, thick):
                if 0 <= x + dx < w and 0 <= y + dy < h:
                    i = (x + dx) * 3
                    img[y + dy][i:i + 3] = colour


def render(path, out, animation=0):
    clip = motion.Clip(path, animation)
    pos = clip.positions()
    frames = [round(k * (clip.frames - 1) / (COLS - 1)) for k in range(COLS)]
    w, h = CELL * COLS, CELL * 2
    img = [bytearray(b"\xff" * (w * 3)) for _ in range(h)]
    for col, f in enumerate(frames):
        for row, (u, v) in enumerate(((0, 1), (2, 1))):  # front: x right; side: z (forward) right
            ox, oy = col * CELL + CELL // 2, row * CELL + CELL - 20
            def px(p):
                # front: seen from +Z, so the character's left (+X) is on the right; side: forward to the right
                return (ox + p[u] * SCALE, oy - (p[v] - target.GROUND_Y) * SCALE)
            line(img, w, h, (col * CELL + 5, oy), (col * CELL + CELL - 5, oy), (150, 150, 150))
            for b in target.BONES:
                parent = target.RIG[b]["parent"]
                # Root's head is the origin, not a joint of the body, so its link to the pelvis is not drawn
                if parent and parent != "Root" and parent in pos and b in pos:
                    colour = (200, 40, 40) if b.endswith("_l") else (40, 40, 200) if b.endswith("_r") else (30, 30, 30)
                    line(img, w, h, px(pos[parent][f]), px(pos[b][f]), colour, 2)
    write_png(out, w, h, img)
    return frames


if __name__ == "__main__":
    print(render(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else 0))
