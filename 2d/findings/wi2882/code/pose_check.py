#!/usr/bin/env python3
"""Pose and framing of each anchor against its direction's mannequin still: IoU of the matte masks, the figure's
height against the mannequin's, and IoU against the left still (how far it copies the left view).
  pose_check.py PREFIX OUT.json   (anchors/<PREFIX>_<dir>_s<seed>/*.png; cliptools venv)"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "cliptools"))
import matte as M  # noqa: E402

DIRS = ["down", "down_left", "left", "up_left", "up", "up_right", "right", "down_right"]
here = Path(__file__).resolve().parents[1]


def mask(p):
    return M.matte(np.asarray(Image.open(p).convert("RGB").resize((480, 832))))[..., 3] > 0


def iou(a, b):
    return float((a & b).sum() / (a | b).sum())


def height(m):
    ys = np.nonzero(m.any(axis=1))[0]
    return ys[-1] - ys[0] + 1


prefix, out = sys.argv[1], sys.argv[2]
still = {d: mask(here.parent / "wi2784/inputs_ai2" / f"still_{d}.png") for d in DIRS}
res = {}
for s in (1, 2):
    for d in DIRS:
        ps = sorted((here / "anchors" / f"{prefix}_{d}_s{s}").glob("*.png"))
        if not ps:
            continue
        m = mask(ps[0])
        res[f"{d}_s{s}"] = {"iou_own": round(iou(m, still[d]), 3), "iou_left_still": round(iou(m, still["left"]), 3),
                            "height_ratio": round(height(m) / height(still[d]), 2)}
        print(f"{d}_s{s}", res[f"{d}_s{s}"])
Path(out).write_text(json.dumps(res, indent=1))
