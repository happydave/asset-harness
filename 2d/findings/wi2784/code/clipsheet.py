#!/usr/bin/env python3
"""Every-frame contact sheet of a folder of PNG frames, each labelled with its index, plus a frame check (mean, std,
share of near-black pixels per frame).  clipsheet.py FRAMES_DIR OUT.jpg [--cols 9] [--scale 0.25] [--glob PATTERN]"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ap = argparse.ArgumentParser()
ap.add_argument("frames", type=Path)
ap.add_argument("out", type=Path)
ap.add_argument("--cols", type=int, default=9)
ap.add_argument("--scale", type=float, default=0.25)
ap.add_argument("--glob", default="*.png")
a = ap.parse_args()
paths = sorted(a.frames.glob(a.glob))
ims = [Image.open(p).convert("RGB") for p in paths]
w, h = int(ims[0].width * a.scale), int(ims[0].height * a.scale)
rows = (len(ims) + a.cols - 1) // a.cols
sheet = Image.new("RGB", (w * a.cols, h * rows), (30, 30, 30))
check = []
for i, im in enumerate(ims):
    arr = np.asarray(im).astype(np.float32)
    check.append({"i": i, "mean": round(float(arr.mean()), 1), "std": round(float(arr.std()), 1),
                  "black_share": round(float((arr.max(-1) < 8).mean()), 4)})
    t = im.resize((w, h), Image.LANCZOS)
    ImageDraw.Draw(t).text((3, 2), str(i), fill=(255, 255, 255))
    sheet.paste(t, ((i % a.cols) * w, (i // a.cols) * h))
sheet.save(a.out, quality=85)
bad = [c for c in check if c["std"] < 2 or c["black_share"] > 0.5]
print(json.dumps({"frames": len(ims), "bad_frames": bad, "mean_range": [min(c["mean"] for c in check), max(c["mean"] for c in check)]}))
