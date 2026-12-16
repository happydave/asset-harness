"""Character profiles and registration: one scale per character, frames aligned by foot or head.

Coordinates are pixel edges: a figure whose lowest opaque row is y has its foot pivot at y + 1 (the floor under it), and
one whose top row is y has its head pivot at y. A pivot's x is the centre of the mean opaque column in its band. Scaling
about the pivot keeps that edge fixed, so a figure grows up from the floor in foot mode.
"""
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from clipio import ClipError, sha256


def bbox(alpha):
    ys, xs = np.nonzero(alpha > 0)
    if len(ys) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def band_rows(box):
    """Rows of a pivot's band: 3% of the height of the figure with this bbox."""
    return max(1, round(0.03 * (box[3] - box[1] + 1)))


def pivot(alpha, mode, rows=None):
    """(x, y) of the foot or head pivot, in edge coordinates. `rows` is the band's height, by default the figure's."""
    b = bbox(alpha)
    if b is None:
        raise ClipError("no opaque pixel to anchor on")
    x0, y0, x1, y1 = b
    k = min(rows or band_rows(b), y1 - y0 + 1)
    band = alpha[y1 - k + 1:y1 + 1] if mode == "foot" else alpha[y0:y0 + k]
    cols = np.nonzero(band > 0)[1]
    x = float(cols.mean()) + 0.5
    return (x, float(y1 + 1)) if mode == "foot" else (x, float(y0))


def build_profile(anchor_rgba, anchor_path, target_height, key):
    if not target_height > 0:
        raise ClipError(f"target height {target_height}: must be above 0")
    b = bbox(anchor_rgba[..., 3])
    if b is None:
        raise ClipError(f"{anchor_path}: the anchor has no opaque pixel after matting")
    h = b[3] - b[1] + 1
    a = anchor_rgba[..., 3]
    return {
        "anchor": str(Path(anchor_path).resolve()),
        "anchor_sha256": sha256(anchor_path),
        "key": key,
        "working_size": [int(anchor_rgba.shape[1]), int(anchor_rgba.shape[0])],
        "bbox": list(b),
        "target_height": float(target_height),
        "scale": float(target_height) / h,
        "foot": list(pivot(a, "foot")),
        "head": list(pivot(a, "head")),
    }


def save_profile(profile, path):
    Path(path).write_text(json.dumps(profile, indent=1))


def load_profile(path, key=None, working_size=None):
    """Reads a saved profile and checks it still describes its anchor, key and working size."""
    prof = json.loads(Path(path).read_text())
    anchor = Path(prof["anchor"])
    if not anchor.is_file():
        raise ClipError(f"{anchor}: the profile's anchor image is missing")
    if sha256(anchor) != prof["anchor_sha256"]:
        raise ClipError(f"{anchor}: the anchor image has changed since the profile was made (sha256 differs)")
    if key is not None and key != prof["key"]:
        raise ClipError(f"{path}: profile made for key {prof['key']!r}, not {key!r}")
    if working_size is not None and list(working_size) != prof["working_size"]:
        raise ClipError(f"{path}: profile made for working size {prof['working_size']}, not {list(working_size)}")
    return prof


def snap(v, step):
    """Round v to a multiple of step, halves away from zero."""
    q = v / step
    return int(math.copysign(math.floor(abs(q) + 0.5), q)) * step


def placement(frame, profile, mode="foot", step=1):
    """Where `frame` lands when registered to `profile`: the pivot it is scaled about, the snapped shift, and how far
    the scaled figure passes each canvas edge in px ("over"; above 0 leaves the canvas)."""
    H, W = frame.shape[:2]
    s = profile["scale"]
    # The shift takes the anchor's band: with each frame's own, a 1 px change at the head can move a still foot's pivot.
    ax, ay = pivot(frame[..., 3], mode, band_rows(profile["bbox"]))
    px, py = pivot(frame[..., 3], mode)
    # Nearer than this the frame keeps its own band's pivot: resampling it by a hair gives the clip another palette.
    if abs(px - ax) > 0.5:
        px = ax
    tx, ty = profile[mode]
    dx, dy = snap(tx - ax, step), snap(ty - ay, step)
    x0, y0, x1, y1 = bbox(frame[..., 3])
    left, right = px + (x0 - px) * s + dx, px + (x1 + 1 - px) * s + dx
    top, bottom = py + (y0 - py) * s + dy, py + (y1 + 1 - py) * s + dy
    return {"pivot": (px, py), "shift": (dx, dy),
            "over": {"top": -top, "bottom": bottom - H, "left": -left, "right": right - W}}


def refusal(name, over):
    """The message for a figure that leaves the canvas, or None when it stays on it. The overhang is rounded up, so a
    refused figure never reads "by 0 px"."""
    worst = max(over, key=over.get)
    v = over[worst]
    if v > 0:
        px = math.ceil(v) if math.isfinite(v) else v       # math.ceil raises on inf
        return f"{name}: the registered figure would leave the canvas on the {worst} side by {px} px"
    return None


def register(frame, profile, mode="foot", step=1, name="frame"):
    """Scale `frame` by the profile's scale about its pivot and shift it (`placement`), on a canvas of the working
    size. Returns (rgba, report). Refuses a frame that would leave the canvas."""
    H, W = frame.shape[:2]
    if [W, H] != profile["working_size"]:
        raise ClipError(f"{name}: size {W}x{H} differs from the profile's working size {profile['working_size']}")
    s = profile["scale"]
    place = placement(frame, profile, mode, step)
    (px, py), (dx, dy) = place["pivot"], place["shift"]
    msg = refusal(name, place["over"])
    if msg:
        raise ClipError(msg)
    if s == 1.0:
        out = np.zeros_like(frame)
        src = frame[max(0, -dy):H - max(0, dy), max(0, -dx):W - max(0, dx)]
        out[max(0, dy):max(0, dy) + src.shape[0], max(0, dx):max(0, dx) + src.shape[1]] = src
    else:
        out = _scale_about(frame, s, px, py, dx, dy)
    return out, {"pivot": [px, py], "shift": [dx, dy], "scale": s}


def _scale_about(frame, s, px, py, dx, dy):
    """Output pixel (u, v) samples input ((u - dx - px) / s + px, (v - dy - py) / s + py), on premultiplied colour."""
    a = frame[..., 3:4].astype(np.float32) / 255
    pre = np.dstack([frame[..., :3].astype(np.float32) * a, a[..., 0] * 255])
    H, W = frame.shape[:2]
    coeffs = (1 / s, 0, px - (dx + px) / s, 0, 1 / s, py - (dy + py) / s)
    chans = [np.asarray(Image.fromarray(pre[..., c]).transform((W, H), Image.AFFINE, coeffs, Image.BICUBIC))
             for c in range(4)]
    alpha = np.clip(chans[3], 0, 255)
    safe = np.where(alpha > 0, alpha / 255, 1)
    rgb = np.clip(np.dstack(chans[:3]) / safe[..., None], 0, 255)
    keep = alpha >= 128                               # binary alpha, as the matte left it; drops bicubic ringing
    return np.dstack([np.where(keep[..., None], rgb, 0), np.where(keep, 255, 0)]).round().astype(np.uint8)
