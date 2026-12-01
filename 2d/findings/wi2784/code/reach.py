#!/usr/bin/env python3
"""Reach of a punch: the figure's leftmost column per frame (key matte), generated against drive, and their Pearson
correlation over the clip and against a shuffled-drive null (drive frames reversed).  reach.py GEN_DIR DRIVE_DIR"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "cliptools"))
import matte as M  # noqa: E402


def left(p):
    a = M.matte(np.asarray(Image.open(p).convert("RGB")))[..., 3] > 0
    return int(np.nonzero(a.any(0))[0].min())


g = [left(p) for p in sorted(Path(sys.argv[1]).glob("*.png"))]
d = [left(p) for p in sorted(Path(sys.argv[2]).glob("*.png"))][:len(g)]
gr, dr = [g[0] - x for x in g], [d[0] - x for x in d]
print(json.dumps({"gen_reach_px": gr, "drive_reach_px": dr, "pearson": round(float(np.corrcoef(gr, dr)[0, 1]), 3),
                  "pearson_vs_reversed_drive": round(float(np.corrcoef(gr, dr[::-1])[0, 1]), 3),
                  "gen_peak": [int(np.argmax(gr)), max(gr)], "drive_peak": [int(np.argmax(dr)), max(dr)]}))
