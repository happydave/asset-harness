#!/usr/bin/env python3
"""One row of 8 anchors in direction order (down, down_left, left, up_left, up, up_right, right, down_right), each
labelled 1-8, for the blind checklist read.  setsheet.py OUT.jpg IMG1 ... IMG8"""
import sys

from PIL import Image, ImageDraw

out, paths = sys.argv[1], sys.argv[2:]
assert len(paths) == 8, "need 8 images"
ims = [Image.open(p).convert("RGB").resize((240, 416)) for p in paths]
s = Image.new("RGB", (240 * 8, 416))
for k, im in enumerate(ims):
    s.paste(im, (240 * k, 0))
    ImageDraw.Draw(s).text((240 * k + 6, 6), str(k + 1), fill=(255, 255, 255))
s.save(out, quality=92)
