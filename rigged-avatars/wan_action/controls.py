"""WI 2839 spike: a known-motion control for measure.py, on a flat green key.

    controls.py OUT_DIR [--frames 81] [--period 16] [--stride 0.30] [--lift 0.10] [--drift 0.0]

A side-on block figure of height H = 600 px: torso, head, two legs with white shoes, whose feet open to STRIDE*H apart at the extreme of
each half cycle; the swinging foot rises to LIFT*H at mid-swing, the other foot stays on the ground. DRIFT*H moves the
whole figure right over the clip. Writes OUT_DIR/f_NNNN.png at 480x832 and OUT_DIR/truth.json.
"""
import argparse
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

W, HGT, H, GROUND = 480, 832, 600, 780
BG, BODY, SHOE = (90, 170, 100), (200, 80, 40), (245, 245, 245)


def frame(t, a):
    im = Image.new("RGB", (W, HGT), BG)
    d = ImageDraw.Draw(im)
    x0 = W / 2 + a.drift * H * t / max(1, a.frames - 1)
    phase = 2 * math.pi * (t % a.period) / a.period
    half = a.stride * H / 2
    hip = (x0, GROUND - 0.48 * H)
    feet = []
    for k in (0, 1):
        ph = phase + k * math.pi
        x = x0 + half * math.cos(ph)
        swinging = math.sin(ph) > 0
        y = GROUND - (a.lift * H * math.sin(ph) if swinging else 0)
        feet.append((x, y))
        d.line([hip, (x, y - 0.03 * H)], fill=BODY, width=int(0.07 * H))
    for x, y in feet:
        d.rectangle([x - 0.05 * H, y - 0.04 * H, x + 0.07 * H, y], fill=SHOE)
    d.rectangle([x0 - 0.09 * H, GROUND - 0.85 * H, x0 + 0.09 * H, hip[1] + 0.02 * H], fill=BODY)
    d.ellipse([x0 - 0.07 * H, GROUND - H, x0 + 0.07 * H, GROUND - 0.85 * H], fill=BODY)
    return im


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--frames", type=int, default=81)
    ap.add_argument("--period", type=int, default=16)
    ap.add_argument("--stride", type=float, default=0.30)
    ap.add_argument("--lift", type=float, default=0.10)
    ap.add_argument("--drift", type=float, default=0.0)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for t in range(a.frames):
        frame(t, a).save(a.out / f"f_{t:04d}.png")
    (a.out / "truth.json").write_text(json.dumps(vars(a) | {"out": str(a.out)}))


if __name__ == "__main__":
    main()
