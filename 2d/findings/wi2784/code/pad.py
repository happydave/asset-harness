#!/usr/bin/env python3
"""Pad every PNG frame (and an anchor) with pure magenta on the left and right, so cliptools' register has room for a
wide stride.  pad.py SRC_DIR DST_DIR [--px 64]"""
import sys
from pathlib import Path

from PIL import Image

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
px = int(sys.argv[sys.argv.index("--px") + 1]) if "--px" in sys.argv else 64
dst.mkdir(parents=True, exist_ok=True)
for p in sorted(src.glob("*.png")):
    im = Image.open(p).convert("RGB")
    c = Image.new("RGB", (im.width + 2 * px, im.height), (255, 0, 255))
    c.paste(im, (px, 0))
    c.save(dst / p.name)
