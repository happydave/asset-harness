#!/usr/bin/env python3
"""A punch in any direction: per frame, the share of the figure's mask outside its frame-0 mask (how far the pose has
left the guard), generated against drive; Pearson over the clip and against the drive reversed.  extent.py GEN DRIVE"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "cliptools"))
import matte as M  # noqa: E402


def masks(d):
    return [M.matte(np.asarray(Image.open(p).convert("RGB")))[..., 3] > 0 for p in sorted(Path(d).glob("*.png"))]


def series(ms):
    m0 = ms[0]
    return [float((m & ~m0).sum() / m0.sum()) for m in ms]


g, d = series(masks(sys.argv[1])), series(masks(sys.argv[2]))
d = d[:len(g)]
print(json.dumps({"pearson": round(float(np.corrcoef(g, d)[0, 1]), 3),
                  "pearson_vs_reversed": round(float(np.corrcoef(g, d[::-1])[0, 1]), 3),
                  "gen_peak": [int(np.argmax(g)), round(max(g), 3)], "drive_peak": [int(np.argmax(d)), round(max(d), 3)]}))
