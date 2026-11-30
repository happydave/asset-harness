"""WI 2839 spike: per-clip motion measures from a folder of PNG frames on a key colour.

    measure.py DIR [--key green|magenta] [--glob '*.png'] [--json OUT.json]

The figure is every pixel that does not lean to the key (green: G - max(R, B) <= 25; magenta: min(R, B) - G <= 25),
closed and reduced to its largest connected part. Lengths are in H, the figure's height in the first frame.
- stride: 95th minus 5th percentile, over frames, of the mask's width in the lowest 8% of H above the ground line
- foot lift: the shoes are the two largest white parts (every channel above 190, spread under 40) of the figure's
  lowest 35% of H, followed as two tracks by continuity; each shoe's planted level is the 95th percentile of its own
  bottom (a camera above the floor sets the far shoe higher in the image), and a frame's lift is the larger height of a
  shoe above its own planted level; the clip's 90th percentile and maximum. Needs the performer's white shoes
- drift: the mask centroid's horizontal range and its net change, last frame minus first
- ground change: mean |RGB - frame 0| below the ground line, outside the figure, over the last third of the frames
- key drift: distance of the background's mean colour (top 15% of the frame, outside the figure) from frame 0's
The ground line is the 95th percentile over frames of the figure's lowest row.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

LEAN = 25


def figure_mask(rgb, key):
    r, g, b = (rgb[..., i].astype(int) for i in range(3))
    lean = g - np.maximum(r, b) if key == "green" else np.minimum(r, b) - g
    fig = lean <= LEAN
    fig = ndimage.binary_closing(fig, iterations=2)
    lab, n = ndimage.label(fig)
    if n == 0:
        return fig
    sizes = ndimage.sum(fig, lab, range(1, n + 1))
    return lab == (1 + int(np.argmax(sizes)))


def shoes(im, m, ground, H):
    """The two largest white parts of the figure's lowest 35% of H, as (centre x, bottom y); fewer when they touch."""
    base = max(0, int(ground - 0.35 * H))
    sub = im[base:].astype(int)
    white = (sub.min(axis=2) > 190) & (sub.max(axis=2) - sub.min(axis=2) < 40)
    white &= ndimage.binary_dilation(m, iterations=3)[base:]
    lab, n = ndimage.label(white)
    if n == 0:
        return []
    sizes = ndimage.sum(white, lab, range(1, n + 1))
    out = []
    for i in np.argsort(sizes)[::-1][:2]:
        if sizes[i] < 0.0005 * H * H:
            continue
        ys, xs = np.nonzero(lab == i + 1)
        out.append((float(xs.mean()), float(base + ys.max())))
    return out


def track_shoes(per_frame):
    """Two shoe tracks by continuity: each frame's shoes go to the tracks that keep the total move smallest.

    One white part means the shoes touch, so both tracks take its bottom."""
    first = next((f for f in per_frame if len(f) == 2), None)
    if first is None:
        return None
    last = sorted(first, key=lambda s: s[1])
    tracks = [[], []]
    for f in per_frame:
        if len(f) == 2:
            keep = sum(np.hypot(f[k][0] - last[k][0], f[k][1] - last[k][1]) for k in (0, 1))
            swap = sum(np.hypot(f[1 - k][0] - last[k][0], f[1 - k][1] - last[k][1]) for k in (0, 1))
            pair = [f[0], f[1]] if keep <= swap else [f[1], f[0]]
            for k in (0, 1):
                tracks[k].append(pair[k][1])
            last = pair
        elif len(f) == 1:
            for k in (0, 1):
                tracks[k].append(f[0][1])
            last = [f[0], f[0]]
        else:
            tracks[0].append(np.nan)
            tracks[1].append(np.nan)
    return [np.array(t) for t in tracks]


def measure(frames, key="green"):
    imgs = [np.asarray(Image.open(f).convert("RGB")) for f in frames]
    masks = [figure_mask(im, key) for im in imgs]
    rows = [np.where(m.any(axis=1))[0] for m in masks]
    tops = [int(r[0]) if len(r) else None for r in rows]
    bots = [int(r[-1]) if len(r) else None for r in rows]
    if tops[0] is None:
        return {"frames": len(frames), "error": "no figure in frame 0"}
    H = bots[0] - tops[0] + 1
    ground = float(np.percentile([b for b in bots if b is not None], 95))
    hgt, wid = masks[0].shape
    spread, cx, shoe_list = [], [], []
    im_by_mask = {id(m): im for m, im in zip(masks, imgs)}
    for m in masks:
        ys, xs = np.nonzero(m)
        cx.append(float(xs.mean()) if len(xs) else float("nan"))
        band = m[max(0, int(ground - 0.08 * H)):int(ground) + 1]
        bx = np.nonzero(band.any(axis=0))[0]
        spread.append(float(bx[-1] - bx[0] + 1) / H if len(bx) else 0.0)
        shoe_list.append(shoes(im_by_mask[id(m)], m, ground, H))
    tracks = track_shoes(shoe_list)
    if tracks is None:
        lift = [0.0] * len(masks)
    else:
        planted = [np.nanpercentile(t, 95) for t in tracks]
        lift = [max(0.0, float(np.nanmax([(planted[k] - tracks[k][i]) / H for k in (0, 1)])))
                if not all(np.isnan(tracks[k][i]) for k in (0, 1)) else 0.0 for i in range(len(masks))]
    cxa = np.array(cx)
    ref = imgs[0].astype(int)
    last = range(2 * len(imgs) // 3, len(imgs))
    g0 = int(min(hgt - 1, ground + 2))
    ground_change = []
    for i in last:
        keep = ~(ndimage.binary_dilation(masks[i] | masks[0], iterations=6))[g0:]
        diff = np.abs(imgs[i].astype(int)[g0:] - ref[g0:]).mean(axis=2)
        ground_change.append(float(diff[keep].mean()) if keep.any() else float("nan"))
    top = int(0.15 * hgt)
    bg0 = ref[:top][~masks[0][:top]].mean(axis=0)
    key_drift = []
    for im, m in zip(imgs, masks):
        sel = ~m[:top]
        key_drift.append(float(np.linalg.norm(im.astype(int)[:top][sel].mean(axis=0) - bg0)) if sel.any() else float("nan"))
    r3 = lambda v: round(float(v), 3)
    return {
        "frames": len(frames), "size": [wid, hgt], "H_px": int(H), "ground_px": r3(ground),
        "stride_H": r3(np.percentile(spread, 95) - np.percentile(spread, 5)),
        "spread_H_p5_p95": [r3(np.percentile(spread, 5)), r3(np.percentile(spread, 95))],
        "lift_H_p90": r3(np.percentile(lift, 90)), "lift_H_max": r3(max(lift)),
        "two_shoe_frames": int(sum(1 for f in shoe_list if len(f) == 2)),
        "drift_range_H": r3((np.nanmax(cxa) - np.nanmin(cxa)) / H), "drift_net_H": r3((cxa[-1] - cxa[0]) / H),
        "ground_change_rgb": r3(np.nanmean(ground_change)), "key_drift_rgb_max": r3(np.nanmax(key_drift)),
        "key_drift_rgb_last": r3(key_drift[-1]),
        "height_H_range": r3((max(b - t for t, b in zip(tops, bots) if t is not None)
                              - min(b - t for t, b in zip(tops, bots) if t is not None)) / H),
        "series": {"spread_H": [r3(v) for v in spread], "lift_H": [r3(v) for v in lift],
                   "cx_H": [r3((v - cxa[0]) / H) for v in cxa]},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", type=Path)
    ap.add_argument("--key", choices=["green", "magenta"], default="green")
    ap.add_argument("--glob", default="*.png")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    frames = sorted(a.dir.glob(a.glob))
    res = measure(frames, a.key)
    res["dir"] = str(a.dir)
    if a.json:
        a.json.write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "series"}))


if __name__ == "__main__":
    main()
