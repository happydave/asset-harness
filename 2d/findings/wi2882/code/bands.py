#!/usr/bin/env python3
"""WI 2882 secondary consistency measure: per-band colour-class shares of a figure against a reference figure.

  bands.py REF.png IMG.png [IMG.png ...]      (cliptools venv)

Each figure (cliptools matte, defaults) is cut into 4 bands of its box height: helmet 0-16%, torso 16-48%, legs
48-86%, feet 86-100%. Each pixel gets the first matching class (HSV; ranges fixed 2026-12-02 from WI 2784's A_left_s2
before any WI 2882 image existed): outline V<0.12; blue H 180-240 S>=0.35; tan H 25-50 S>=0.3 V>=0.5; brown H 15-45
S>=0.35; steel S<0.15 V>=0.45; mail S<0.25; other. Per image: the total-variation distance of each band's class
shares from the reference's, and their median.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "cliptools"))
import matte as M  # noqa: E402

BANDS = [("helmet", 0.0, 0.16), ("torso", 0.16, 0.48), ("legs", 0.48, 0.86), ("feet", 0.86, 1.0)]
CLASSES = ["outline", "blue", "tan", "brown", "steel", "mail", "other"]


def classify(rgb):
    hsv = np.asarray(Image.fromarray(rgb).convert("HSV")).astype(np.float32)
    h, s, v = hsv[..., 0] * 360 / 255, hsv[..., 1] / 255, hsv[..., 2] / 255
    rules = [v < 0.12, (h >= 180) & (h <= 240) & (s >= 0.35), (h >= 25) & (h <= 50) & (s >= 0.3) & (v >= 0.5),
             (h >= 15) & (h <= 45) & (s >= 0.35), (s < 0.15) & (v >= 0.45), s < 0.25]
    cls = np.full(h.shape, len(CLASSES) - 1)
    for i in reversed(range(len(rules))):
        cls[rules[i]] = i
    return cls


def shares(path):
    a = M.matte(np.asarray(Image.open(path).convert("RGB")))
    fig = a[..., 3] > 0
    cls = classify(a[..., :3])
    ys = np.nonzero(fig.any(axis=1))[0]
    y0, y1 = ys[0], ys[-1] + 1
    out = {}
    for name, lo, hi in BANDS:
        r0, r1 = y0 + int(lo * (y1 - y0)), y0 + int(hi * (y1 - y0))
        c = cls[r0:r1][fig[r0:r1]]
        out[name] = [float((c == i).mean()) if c.size else 0.0 for i in range(len(CLASSES))]
    return out


def main():
    ref = shares(sys.argv[1])
    res = {"ref": sys.argv[1], "classes": CLASSES, "ref_shares": ref, "images": {}}
    for p in sys.argv[2:]:
        s = shares(p)
        tv = {b: round(0.5 * float(np.abs(np.array(s[b]) - np.array(ref[b])).sum()), 3) for b in s}
        res["images"][p] = {"tv": tv, "median_tv": round(float(np.median(list(tv.values()))), 3), "shares": s}
        print(Path(p).name, tv, "median", res["images"][p]["median_tv"])
    return res


if __name__ == "__main__":
    r = main()
    Path("bands_last.json").write_text(json.dumps(r, indent=1))
