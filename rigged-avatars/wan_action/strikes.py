"""WI 2851 spike: strike counter, extent of the move and return to stance, from a folder of PNG frames on green.

    strikes.py DIR [--glob '*.png'] [--json OUT.json]

Lengths are in H, the figure's height in frame 0 (measure.py's mask and shoe lift, imported unchanged).
- reach: per frame, how far the figure's mask extends left of its waist (the median x of the mask between 40% and 55%
  of H below the top) within the top 45% of H, minus frame 0's. The figure faces left, so a straight punch raises it.
- lift: measure.py's per-frame shoe lift. A kick raises it.
- counts: peaks of each series, median-filtered over 3 frames, with hysteresis: a strike starts above HI and ends
  below LO (reach 0.12 / 0.06, lift 0.12 / 0.05, set before any clip was counted); one still above HI at the last
  frame counts and is flagged open.
- return: the IoU of the last frame's mask with frame 0's.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

import measure

THRESH = {"reach": (0.12, 0.06), "lift": (0.12, 0.05)}


def count(series, hi, lo):
    s = ndimage.median_filter(np.asarray(series, float), size=3, mode="nearest")
    n, up, starts = 0, False, []
    for i, v in enumerate(s):
        if not up and v > hi:
            up, n = True, n + 1
            starts.append(i)
        elif up and v < lo:
            up = False
    return n, starts, bool(up)


def strikes(frames):
    imgs = [np.asarray(Image.open(f).convert("RGB")) for f in frames]
    masks = [measure.figure_mask(im, "green") for im in imgs]
    rows0 = np.where(masks[0].any(axis=1))[0]
    top0, H = int(rows0[0]), int(rows0[-1] - rows0[0] + 1)
    reach = []
    for m in masks:
        rows = np.where(m.any(axis=1))[0]
        if not len(rows):
            reach.append(np.nan)
            continue
        top = int(rows[0])
        waist = m[top + int(0.40 * H):top + int(0.55 * H)]
        wx = np.nonzero(waist)[1]
        upper = m[top:top + int(0.45 * H)]
        ux = np.nonzero(upper.any(axis=0))[0]
        reach.append((float(np.median(wx)) - float(ux[0])) / H if len(wx) and len(ux) else np.nan)
    reach = np.array(reach) - reach[0]
    lift = measure.measure(frames)["series"]["lift_H"]
    out = {"frames": len(frames), "H_px": H}
    for name, s in (("reach", reach), ("lift", lift)):
        n, starts, open_ = count(np.nan_to_num(s), *THRESH[name])
        out[name] = {"count": n, "starts": starts, "open_at_end": open_, "max_H": round(float(np.nanmax(s)), 3)}
    inter = np.logical_and(masks[0], masks[-1]).sum()
    union = np.logical_or(masks[0], masks[-1]).sum()
    out["return_iou"] = round(float(inter / union), 3)
    out["series"] = {"reach_H": [round(float(v), 3) for v in reach], "lift_H": lift}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", type=Path)
    ap.add_argument("--glob", default="*.png")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    frames = sorted(a.dir.glob(a.glob))
    res = strikes(frames)
    res["dir"] = str(a.dir)
    if a.json:
        a.json.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "series"}))


if __name__ == "__main__":
    main()
