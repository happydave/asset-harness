#!/usr/bin/env python3
"""WI 2784 arm (a): how well each Qwen-Image-Edit anchor keeps its mannequin's pose, framing and key, and one character.

  measure_anchors.py <wi2784 findings dir>   (run with ../../../cliptools/.venv/bin/python)

Per anchor: cliptools' matte at its defaults (loose 35, tight 70, despill 2), the share it cleared, the opaque pixels
outside the largest figure component (stray islands), the background's median colour, IoU of the figure mask against
the mannequin still's mask, the bounding-box height ratio and centre offset (share of frame height), and absent colours
against the `left` anchor of the same seed (one character across directions). Writes sheets/anchors.json.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

D = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(D.parents[1] / "cliptools"))
import matte as M  # noqa: E402
import qc  # noqa: E402

DIRS = ["down", "down_left", "left", "up_left", "up", "up_right", "right", "down_right"]


def load(p):
    return np.asarray(Image.open(p).convert("RGB"))


def bbox(mask):
    ys, xs = np.nonzero(mask)
    return xs.min(), ys.min(), xs.max(), ys.max()


def anchor_path(di, seed):
    return next((D / "anchors" / f"A_{di}_s{seed}").glob("*.png"))


def main():
    rep = {"matte": {"key": "magenta", "loose": 35, "tight": 70, "despill": 2}, "anchors": {}}
    mattes = {}
    for seed in (1, 2):
        for di in DIRS:
            rgb = load(anchor_path(di, seed))
            man = load(D / "renders" / "walk" / di / "still" / "mannequin.png")
            a = M.matte(rgb, name=f"{di} s{seed}")
            fig = a[..., 3] > 0
            mfig = M.matte(man)[..., 3] > 0
            lab, n = ndimage.label(fig, structure=np.ones((3, 3), bool))
            sizes = ndimage.sum(fig, lab, range(1, n + 1)) if n else []
            main_px = int(max(sizes)) if n else 0
            bg = ~fig
            x0, y0, x1, y1 = bbox(fig)
            mx0, my0, mx1, my1 = bbox(mfig)
            H = fig.shape[0]
            mattes[(di, seed)] = a
            rep["anchors"][f"{di}_s{seed}"] = {
                "cleared_share": round(float(bg.mean()), 4),
                "stray_px": int(fig.sum() - main_px), "components": int(n),
                "bg_median_rgb": [int(v) for v in np.median(rgb[bg], axis=0)] if bg.any() else None,
                "iou_vs_mannequin": round(float((fig & mfig).sum() / (fig | mfig).sum()), 4),
                "height_ratio": round((y1 - y0 + 1) / (my1 - my0 + 1), 3),
                "centre_dx_share": round(((x0 + x1) / 2 - (mx0 + mx1) / 2) / H, 3),
                "centre_dy_share": round(((y0 + y1) / 2 - (my0 + my1) / 2) / H, 3),
                "touches_frame_edge": bool(fig[0].any() or fig[-1].any() or fig[:, 0].any() or fig[:, -1].any()),
            }
    for seed in (1, 2):
        ref = mattes[("left", seed)]
        for di in DIRS:
            r = qc.absent_colours([mattes[(di, seed)]], ref)
            rep["anchors"][f"{di}_s{seed}"]["absent_vs_left"] = round(r["value"], 4)
    (D / "sheets").mkdir(exist_ok=True)
    (D / "sheets" / "anchors.json").write_text(json.dumps(rep, indent=1))
    print("anchor          clr   stray  iou   h_ratio dx     dy     edge absent bg")
    for k, v in rep["anchors"].items():
        print(f"{k:15s} {v['cleared_share']:.3f} {v['stray_px']:6d} {v['iou_vs_mannequin']:.3f} {v['height_ratio']:.3f}  "
              f"{v['centre_dx_share']:+.3f} {v['centre_dy_share']:+.3f} {str(v['touches_frame_edge'])[0]}    "
              f"{v['absent_vs_left']:.3f}  {v['bg_median_rgb']}")


if __name__ == "__main__":
    main()
