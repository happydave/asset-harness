#!/usr/bin/env python3
"""Does a generated clip follow its driving mannequin?  follow.py GEN_DIR DRIVE_DIR [--offset 0]

Per frame k: IoU of the generated figure's key matte with the drive's frame k matte (follow), and with the drive's
frame 0 matte (the frozen-pose null). Both mattes are cliptools' defaults. Also reports the same over the lower half of
the drive's figure box (the legs), where a walk's motion is. Prints JSON: per-frame values and means."""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "cliptools"))
import matte as M  # noqa: E402

gen = sorted(Path(sys.argv[1]).glob("*.png"))
drv = sorted(Path(sys.argv[2]).glob("*.png"))
off = int(sys.argv[sys.argv.index("--offset") + 1]) if "--offset" in sys.argv else 0


def fig(p):
    return M.matte(np.asarray(Image.open(p).convert("RGB")))[..., 3] > 0


def iou(a, b):
    return float((a & b).sum() / max((a | b).sum(), 1))


d0 = fig(drv[off])
ys = np.nonzero(d0)[0]
legs = np.zeros_like(d0)
legs[(ys.min() + ys.max()) // 2:] = True
rows = []
for k, g in enumerate(gen):
    if off + k >= len(drv):
        break
    G, Dk = fig(g), fig(drv[off + k])
    rows.append({"k": k, "follow": iou(G, Dk), "null": iou(G, d0),
                 "follow_legs": iou(G & legs, Dk & legs), "null_legs": iou(G & legs, d0 & legs)})
m = {key: round(float(np.mean([r[key] for r in rows[1:]])), 4) for key in ("follow", "null", "follow_legs", "null_legs")}
wins = sum(r["follow_legs"] > r["null_legs"] for r in rows[1:])
moving = [r for r in rows[1:] if iou(fig(drv[off + r["k"]]) & legs, d0 & legs) < 0.8]
print(json.dumps({"frames": len(rows), "means_excl_frame0": m, "legs_follow_beats_null": f"{wins}/{len(rows) - 1}",
                  "frames_where_drive_legs_moved(<0.8 IoU to frame0)": len(moving),
                  "on_moved_frames": {k: round(float(np.mean([r[k] for r in moving])), 4) for k in ("follow_legs", "null_legs")} if moving else None}))
