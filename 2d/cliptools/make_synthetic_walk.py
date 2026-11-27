#!/usr/bin/env python3
"""A deterministic walk-in-place clip on a magenta key, standing in for a generated one: an outlined figure whose legs
open a gap, a background that drifts from (255, 0, 255) to (190, 20, 240) over the clip, and a Gaussian blur of 1.5 px
for a video VAE's soft edges.

    python make_synthetic_walk.py OUT_DIR [--frames 33] [--period 16]

Writes OUT_DIR/f_0000.png ... at 384x512 (a 48x64 sprite at 8x).
"""
import argparse
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

W, H = 384, 512
OUTLINE = (25, 20, 30)
SKIN, SHIRT, TROUSERS, FAR_TROUSERS, SHOE = (230, 190, 160), (60, 110, 190), (110, 80, 60), (80, 58, 44), (40, 40, 40)
HIP, LEG, ARM, SHOULDER = (192, 330), 118, 92, (192, 215)


def limb(d, start, angle, length, width, colour, outline=8):
    end = (start[0] + length * math.sin(angle), start[1] + length * math.cos(angle))
    d.line([start, end], fill=OUTLINE, width=width + 2 * outline)
    d.line([start, end], fill=colour, width=width)
    return end


def frame(t, frames, period):
    k = t / max(1, frames - 1)
    bg = (round(255 - 65 * k), round(20 * k), round(255 - 15 * k))
    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)
    phase = 2 * math.pi * (t % period) / period
    swing = 0.45 * math.sin(phase)
    bob = round(4 * abs(math.cos(phase)))
    hip = (HIP[0], HIP[1] - bob)
    sh = (SHOULDER[0], SHOULDER[1] - bob)
    limb(d, sh, swing, ARM, 22, SHIRT)                            # far arm
    foot = limb(d, hip, -swing, LEG, 34, FAR_TROUSERS)            # far leg
    d.ellipse([foot[0] - 22, foot[1] - 10, foot[0] + 30, foot[1] + 14], fill=SHOE, outline=OUTLINE, width=6)
    d.rounded_rectangle([sh[0] - 42, sh[1] - 12, sh[0] + 42, hip[1] + 8], 18, fill=SHIRT, outline=OUTLINE, width=8)
    foot = limb(d, hip, swing, LEG, 34, TROUSERS)                 # near leg
    d.ellipse([foot[0] - 22, foot[1] - 10, foot[0] + 30, foot[1] + 14], fill=SHOE, outline=OUTLINE, width=6)
    limb(d, sh, -swing, ARM, 22, SHIRT)                           # near arm
    d.ellipse([sh[0] - 40, sh[1] - 92, sh[0] + 40, sh[1] - 8], fill=SKIN, outline=OUTLINE, width=8)
    return im.filter(ImageFilter.GaussianBlur(1.5))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out"); ap.add_argument("--frames", type=int, default=33); ap.add_argument("--period", type=int, default=16)
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    for t in range(a.frames):
        frame(t, a.frames, a.period).save(out / f"f_{t:04d}.png")
    print(f"{a.frames} frames at {W}x{H} -> {out}")


if __name__ == "__main__":
    main()
