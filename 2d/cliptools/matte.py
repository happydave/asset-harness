"""Key-colour matting with two thresholds and despill.

A pixel's key excess measures how far it leans to the key colour: min(R, B) - G for magenta, G - max(R, B) for green.
- Tight band (excess >= tight): background anywhere, so gaps the figure encloses are cleared.
- Loose band (excess >= loose): background only where its 8-connected region touches the frame border, so a figure colour
  that merely leans to the key survives inside the figure.
Figure pixels within `despill` px (Euclidean) of the background lose their key excess.
"""
import numpy as np
from scipy import ndimage

from clipio import ClipError

KEYS = {"magenta": (255, 0, 255), "green": (0, 190, 60)}
EIGHT = np.ones((3, 3), bool)


def key_excess(rgb, key):
    a = rgb[..., :3].astype(np.int32)
    if key == "magenta":
        return np.minimum(a[..., 0], a[..., 2]) - a[..., 1]
    if key == "green":
        return a[..., 1] - np.maximum(a[..., 0], a[..., 2])
    raise ClipError(f"unknown key {key!r}; use one of {sorted(KEYS)}")


def background(rgb, key, loose, tight):
    """Boolean background mask under the two-threshold rule."""
    e = key_excess(rgb, key)
    near = e >= loose
    lab, _ = ndimage.label(near, structure=EIGHT)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    border = border[border > 0]
    return (e >= tight) | np.isin(lab, border)


def despill(rgb, bg, key, distance):
    """Figure pixels within `distance` px of the background lose their key excess; others are unchanged."""
    out = rgb[..., :3].astype(np.int32).copy()
    if distance <= 0 or not bg.any():
        return out.astype(np.uint8)
    near = (~bg) & (ndimage.distance_transform_edt(~bg) <= distance)
    if key == "magenta":
        e = np.minimum(out[..., 0], out[..., 2]) - out[..., 1]
        hit = near & (e > 0)
        out[..., 0][hit] -= e[hit]; out[..., 2][hit] -= e[hit]
    else:
        m = np.maximum(out[..., 0], out[..., 2])
        hit = near & (out[..., 1] > m)
        out[..., 1][hit] = m[hit]
    return out.astype(np.uint8)


def matte(rgb, key="magenta", loose=35, tight=70, despill_px=2, name="frame"):
    """(H, W, 3 or 4) uint8 -> (H, W, 4) RGBA with binary alpha. Refuses a frame the matte clears entirely."""
    bg = background(rgb, key, loose, tight)
    if bg.all():
        raise ClipError(f"{name}: the matte cleared the whole frame (share cleared 1.000); "
                        f"the figure may wear the key colour, so render it on another key")
    out = despill(rgb, bg, key, despill_px)
    return np.dstack([out, np.where(bg, 0, 255).astype(np.uint8)])


def matte_clip(frames, key="magenta", loose=35, tight=70, despill_px=2, names=None):
    names = names or [f"frame {i}" for i in range(len(frames))]
    return [matte(f, key, loose, tight, despill_px, n) for f, n in zip(frames, names)]
