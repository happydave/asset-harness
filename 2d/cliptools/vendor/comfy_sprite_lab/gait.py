"""Loop-period search and gait-phase signals, adapted from comfy-sprite-lab.

Source: https://github.com/themessie/comfy-sprite-lab at d08fffd50c6203956ca2a3e04ad11d1d6e438cd9 —
`forge.select`, `gen_wan_walk.foot_lift` and `gen_wan_walk.leg_spread`.
Copyright (c) 2026 themessie. MIT License; the full text is in LICENSE beside this file.

Modified from the originals:
- `period` is `select`'s period search alone. It takes RGBA arrays whose transparent pixels are background, instead of
  image files and a key name, and returns the period and the scores rather than frame indices; picking frames is the
  caller's. A period with no pair of frames to compare is skipped, where the original would average an empty list.
- `foot_lift` and `leg_spread` take a boolean figure mask instead of an image and a key-colour mask function.
"""
import numpy as np
from PIL import Image


def period(frames, n):
    """The period P at which the figure repeats best, or None when nothing repeats clearly.

    frames: (H, W, 4) uint8 RGBA arrays, background transparent. n: the number of frames to be taken from one cycle.
    Returns (P or None, scores {p: mean distance}, base mean pairwise distance). Small grey copies with the background
    blanked are compared; the best period is taken, not the shortest good one, because half a walk cycle is one step.
    Ties go to the shortest period."""
    m = len(frames)
    arr = []
    for f in frames:
        a = f[..., :3].copy(); a[f[..., 3] == 0] = 0
        arr.append(np.asarray(Image.fromarray(a).convert("L").resize((40, 50), Image.BILINEAR), np.float32))
    sm = np.stack(arr); d = np.abs(sm[:, None] - sm[None]).mean((2, 3))
    base = float(d[np.triu_indices(m, 1)].mean()) if m > 1 else 0.0
    scores = {p: float(np.mean([d[t, t + p] for t in range(1, m - p)]))
              for p in range(max(4, n // 2), int(0.8 * (m - 1)) + 1) if m - p > 1}
    if not scores or min(scores.values()) > 0.7 * base:
        return None, scores, base
    return min(scores, key=scores.get), scores, base


def foot_lift(m):
    """How far one foot is lifted above the other, minus a penalty for sideways splay and flung-out arms, relative to the
    figure height. m: (H, W) bool figure mask."""
    ys, xs = np.nonzero(m)
    if len(ys) == 0:
        return 0.0
    y0, y1 = ys.min(), ys.max(); h = y1 - y0 + 1
    low = m[y1 - h // 5:y1 + 1]; cols = np.nonzero(low.any(0))[0]
    if len(cols) < 2:
        return 0.0
    mid = (cols[0] + cols[-1]) // 2
    feet = [np.nonzero(m[:, s].any(1))[0] for s in (slice(0, mid), slice(mid, None))]
    lift = abs(int(feet[0].max()) - int(feet[1].max())) if all(len(f) for f in feet) else 0
    splay = (cols[-1] - cols[0]) / h
    band = m[y0 + h * 2 // 5:y0 + h * 3 // 5]
    arms = (np.ptp(np.nonzero(band.any(0))[0]) if band.any() else 0) / h
    return float(lift / h - 0.5 * max(0.0, splay - 0.35) - 0.5 * max(0.0, arms - 0.55))


def leg_spread(m):
    """Width of the lowest fifth of the figure plus twice the foot lift, in pixels. m: (H, W) bool figure mask."""
    ys, xs = np.nonzero(m)
    if len(ys) == 0:
        return 0.0
    y0, y1 = ys.min(), ys.max(); low = m[y1 - (y1 - y0) // 5:y1 + 1]
    cols = np.nonzero(low.any(0))[0]; width = cols[-1] - cols[0] if len(cols) else 0
    mid = (cols[0] + cols[-1]) // 2 if len(cols) else 0
    feet = [np.nonzero(m[:, s].any(1))[0] for s in (slice(0, mid), slice(mid, None))]
    lift = abs(int(feet[0].max()) - int(feet[1].max())) if all(len(f) for f in feet) else 0
    return float(width + 2 * lift)
