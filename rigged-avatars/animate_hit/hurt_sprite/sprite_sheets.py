#!/usr/bin/env python3
"""Coded sheets of built sprites for a blind read: each at sprite size, and enlarged four times.

  sprite_sheets.py BUILT OUT_DIR KEY.json SEED NAME...

Codes are drawn from SEED and written in code order as <code>_x1.png and <code>_x4.png, cells in play order under their
number and hold time, on grey. The key goes to KEY.json, outside OUT_DIR.
"""
import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from build import on_grey

BAR = 16


def sheet(paths, ms, zoom, cols):
    ims = [on_grey(p, zoom) for p in paths]
    w, h = max(ims[0].width, 84), ims[0].height + BAR
    s = Image.new("RGB", (w * cols, h * -(-len(ims) // cols)), "white")
    d = ImageDraw.Draw(s)
    for i, (im, t) in enumerate(zip(ims, ms)):
        x, y = i % cols * w, i // cols * h
        s.paste(im, (x, y + BAR))
        d.text((x + 4, y + 2), f"{i + 1}: {t} ms", fill="black")
        d.line([(x, y), (x, y + h)], fill="white")
    return s


def main():
    built, out, key, seed = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4])
    names = sorted(sys.argv[5:])
    if out.resolve() in key.resolve().parents:
        raise SystemExit("the key must be outside the sheets' folder")
    out.mkdir(parents=True)
    rng = random.Random(seed)
    rng.shuffle(names)
    table = {}
    for n, name in zip(sorted(rng.sample(range(10, 100), len(names))), names):
        ps = sorted((built / name / "frames").glob("*.png"))
        ms = [f["duration"] for f in json.loads((built / name / f"{name}.json").read_text())["frames"].values()]
        table[f"V{n}"] = name
        sheet(ps, ms, 1, len(ps)).save(out / f"V{n}_x1.png")
        sheet(ps, ms, 4, 3).save(out / f"V{n}_x4.png")
    key.write_text(json.dumps(table, indent=1) + "\n")


if __name__ == "__main__":
    main()
