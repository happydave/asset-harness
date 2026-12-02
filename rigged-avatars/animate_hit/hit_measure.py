#!/usr/bin/env python3
"""WI 2877 spike: a generated hit-reaction clip against its drive.

    hit_measure.py GEN_DIR DRIVE_DIR [--gen-key magenta|green] [--pre 9] [--mirror-drive] [--json OUT]

GEN_DIR holds the generated frames, DRIVE_DIR the drive's mannequin pass (magenta), both as sorted PNGs, 33 each. Masks
come from cliptools' matte (loose 35, tight 70). Per frame i:
- follow f[i], IoU of the generated mask with the drive's; self-motion, 1 - IoU with frame pre-1 (sg for the clip, sc
  for the drive); W, the frames i >= pre where sc[i] > 0.1. follow_pre, follow_w and null_w as WI 2850's follow.py;
  self_gen_after, the clip's largest self-motion from frame pre on (the static control's statistic);
- top point: the centroid x of the top 12% of the mask's rows, and the mask's top row y, less frame pre-1's; Pearson r
  of the clip against the drive over W on x and on y, and the sign of each at the drive's largest excursion;
- step c[i] = 1 - IoU(m[i], m[i-1]) for i >= pre: the clip's largest step, its frame, and its ratio to the drive's.
Also the minimum per-frame luma standard deviation (WI 2834's real-frame rule: above 4).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "2d" / "cliptools"))
import matte as M  # noqa: E402

FRAMES = 33


def frames(d):
    ps = sorted(Path(d).glob("*.png"))
    if len(ps) != FRAMES:
        raise SystemExit(f"{d}: {len(ps)} frames, expected {FRAMES}")
    return [np.asarray(Image.open(p).convert("RGB")) for p in ps]


def masks(rgbs, key):
    return [M.matte(x, key)[..., 3] > 0 for x in rgbs]


def iou(a, b):
    u = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / u) if u else 1.0


def top_point(m):
    ys = np.nonzero(m.any(axis=1))[0]
    y0, y1 = int(ys[0]), int(ys[-1])
    band = m[y0:y0 + max(1, int(round(0.12 * (y1 - y0 + 1))))]
    xs = np.nonzero(band)[1]
    return float(xs.mean()), float(y0)


def pearson(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if a.std() == 0 or b.std() == 0:
        return None
    return round(float(np.corrcoef(a, b)[0, 1]), 3)


def measure(gen_rgb, drv_rgb, gen_key, pre):
    g, c = masks(gen_rgb, gen_key), masks(drv_rgb, "magenta")
    n = FRAMES
    f = [iou(g[i], c[i]) for i in range(n)]
    sg = [1 - iou(g[i], g[pre - 1]) for i in range(n)]
    sc = [1 - iou(c[i], c[pre - 1]) for i in range(n)]
    w = [i for i in range(pre, n) if sc[i] > 0.1]
    fp = float(np.mean(f[:pre]))
    r = {"luma_sd_min": round(min(float(np.asarray(Image.fromarray(x).convert("L")).std()) for x in gen_rgb), 1),
         "window": w, "follow_pre": round(fp, 3),
         "follow_w": round(float(np.mean([f[i] for i in w])), 3) if w else None,
         "null_w": round(float(np.mean([(1 - sc[i]) * fp for i in w])), 3) if w else None,
         "self_gen_after": round(max(sg[pre:]), 3), "self_gen_after_frame": pre + int(np.argmax(sg[pre:])),
         "self_drive_after": round(max(sc[pre:]), 3)}
    tg, tc = [top_point(m) for m in g], [top_point(m) for m in c]
    for ax, k in (("x", 0), ("y", 1)):
        dg = [p[k] - tg[pre - 1][k] for p in tg]
        dc = [p[k] - tc[pre - 1][k] for p in tc]
        pk = max(range(pre, n), key=lambda i: abs(dc[i]))
        r[f"top_{ax}"] = {"r": pearson([dg[i] for i in w], [dc[i] for i in w]) if len(w) > 2 else None,
                          "drive_peak_frame": pk, "drive_at_peak": round(dc[pk], 1), "gen_at_peak": round(dg[pk], 1),
                          "sign_agrees": bool(np.sign(dg[pk]) == np.sign(dc[pk])) if dc[pk] else None,
                          "drive_excursion": round(max(abs(v) for v in dc[pre:]), 1),
                          "gen": [round(v, 1) for v in dg], "drive": [round(v, 1) for v in dc]}
    stg = [1 - iou(g[i], g[i - 1]) for i in range(pre, n)]
    stc = [1 - iou(c[i], c[i - 1]) for i in range(pre, n)]
    r["step"] = {"gen_max": round(max(stg), 3), "gen_max_frame": pre + int(np.argmax(stg)),
                 "drive_max": round(max(stc), 3), "drive_max_frame": pre + int(np.argmax(stc)),
                 "ratio": round(max(stg) / max(stc), 2) if max(stc) else None,
                 "gen": [round(v, 3) for v in stg], "drive": [round(v, 3) for v in stc]}
    r["follow"] = [round(v, 3) for v in f]
    r["self_gen"] = [round(v, 3) for v in sg]
    r["self_drive"] = [round(v, 3) for v in sc]
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gen", type=Path)
    ap.add_argument("drive", type=Path)
    ap.add_argument("--gen-key", default="magenta", choices=["magenta", "green"])
    ap.add_argument("--pre", type=int, default=9)
    ap.add_argument("--mirror-drive", action="store_true", help="flip the drive left-right (check 3's negative)")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    drv = frames(a.drive)
    if a.mirror_drive:
        drv = [np.ascontiguousarray(x[:, ::-1]) for x in drv]
    r = measure(frames(a.gen), drv, a.gen_key, a.pre)
    r.update({"gen": str(a.gen), "drive": str(a.drive), "mirror_drive": a.mirror_drive})
    if a.json:
        a.json.write_text(json.dumps(r, indent=1))
    short = {k: r[k] for k in ("luma_sd_min", "follow_pre", "follow_w", "null_w", "self_gen_after")}
    short.update({f"top_{ax}": {k: r[f"top_{ax}"][k] for k in ("r", "sign_agrees", "drive_excursion")} for ax in "xy"})
    short["step"] = {k: r["step"][k] for k in ("gen_max", "gen_max_frame", "drive_max", "ratio")}
    print(json.dumps(short))


if __name__ == "__main__":
    main()
