#!/usr/bin/env python3
"""Share of a figure's opaque pixels that are the tunic's blue (OKLab-free: HSV hue 190-230 deg, saturation > 0.35,
value > 0.25), per frame of cliptools-matted or key frames, beside the anchor's.  blue_share.py ANCHOR.png FRAMES_DIR..."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "cliptools"))
import matte as M  # noqa: E402


def share(p):
    a = M.matte(np.asarray(Image.open(p).convert("RGB")))
    fig = a[..., 3] > 0
    hsv = np.asarray(Image.fromarray(a[..., :3]).convert("HSV")).astype(np.float32)
    h, s, v = hsv[..., 0] * 360 / 255, hsv[..., 1] / 255, hsv[..., 2] / 255
    blue = fig & (h >= 190) & (h <= 230) & (s > 0.35) & (v > 0.25)
    return float(blue.sum() / fig.sum())


out = {"anchor": round(share(sys.argv[1]), 4)}
for d in sys.argv[2:]:
    vals = [share(p) for p in sorted(Path(d).glob("*.png"))]
    out[d] = {"min": round(min(vals), 4), "median": round(float(np.median(vals)), 4), "max": round(max(vals), 4),
              "frames": len(vals)}
print(json.dumps(out))
