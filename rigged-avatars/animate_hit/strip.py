#!/usr/bin/env python3
"""Onset strip: frames FIRST..LAST of a clip folder, cropped to the figure, labelled.  strip.py DIR OUT FIRST LAST"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

d, out, a, b = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
ps = sorted(d.glob("*.png"))[a:b + 1]
ims = [Image.open(p).convert("RGB").crop((40, 80, 360, 760)).resize((200, 425)) for p in ps]
s = Image.new("RGB", (200 * len(ims), 425))
for k, im in enumerate(ims):
    s.paste(im, (200 * k, 0))
    ImageDraw.Draw(s).text((200 * k + 4, 4), str(a + k), fill=(255, 255, 255))
s.save(out, quality=90)
