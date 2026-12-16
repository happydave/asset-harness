#!/usr/bin/env python3
"""Coded sheets for a blind read: each clip folder as an every-frame sheet and a larger strip of frames 8-18.

  blind_set.py OUT_DIR KEY.json SEED NAME=FRAMES_DIR...

Codes are drawn from SEED and the files are written in code order, as <code>_all.jpg and <code>_8-18.jpg. The key goes
to KEY.json, outside OUT_DIR. The same layout for every clip: WI 2877's sheet (11 columns of 120 px), and the strip in
two rows at 300 px a frame.
"""
import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def sheet(paths, first, cols, width):
    im0 = Image.open(paths[0])
    h = round(im0.height * width / im0.width)
    s = Image.new("RGB", (width * cols, h * -(-len(paths) // cols)), "white")
    d = ImageDraw.Draw(s)
    for n, p in enumerate(paths):
        x, y = (n % cols) * width, (n // cols) * h
        s.paste(Image.open(p).convert("RGB").resize((width, h), Image.LANCZOS), (x, y))
        d.text((x + 3, y + 2), str(first + n), fill="white")
    return s


def main():
    out, key, seed = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
    clips = dict(a.split("=", 1) for a in sys.argv[4:])
    if out.resolve() in key.resolve().parents:
        raise SystemExit("the key must be outside the sheets' folder")
    out.mkdir(parents=True)
    rng = random.Random(seed)
    names = sorted(clips)
    rng.shuffle(names)
    codes = sorted(rng.sample(range(10, 100), len(names)))
    table = {}
    for n, name in zip(codes, names):
        ps = sorted(Path(clips[name]).glob("*.png"))
        if len(ps) != 33:
            raise SystemExit(f"{name}: {len(ps)} frames")
        table[f"T{n}"] = name
        sheet(ps, 0, 11, 120).save(out / f"T{n}_all.jpg", quality=92)
        sheet(ps[8:19], 8, 6, 300).save(out / f"T{n}_8-18.jpg", quality=92)
    key.write_text(json.dumps(table, indent=1) + "\n")


if __name__ == "__main__":
    main()
