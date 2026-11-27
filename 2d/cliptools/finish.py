"""Final-scale frames: composite over the key, downscale, re-key, erode, then one palette per character."""
import numpy as np
from PIL import Image
from scipy import ndimage

from clipio import ClipError
from matte import KEYS, matte
from vendor.comfy_sprite_lab import palette as palettes
from vendor.comfy_sprite_lab.pixelops import kcentroid_down

CROSS = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], bool)


def composite(rgba, key):
    a = rgba[..., 3:4].astype(np.float32) / 255
    k = np.array(KEYS[key], np.float32)
    return (rgba[..., :3] * a + k * (1 - a)).round().astype(np.uint8)


def downscale(rgb, mode, f=None, size=None, name="frame"):
    """mode 'kcentroid': integer factor f, true colour; mode 'smooth': LANCZOS to size (w, h)."""
    H, W = rgb.shape[:2]
    if mode == "kcentroid":
        if W % f or H % f:
            raise ClipError(f"{name}: working size {W}x{H} is not divisible by the k-centroid factor {f}")
        return np.asarray(kcentroid_down(Image.fromarray(rgb), f, true_colour=True))
    if mode == "smooth":
        return np.asarray(Image.fromarray(rgb).resize(tuple(size), Image.LANCZOS))
    raise ValueError(f"unknown downscale mode {mode!r}")


def erode(rgba, n):
    """Clear opaque pixels 4-adjacent to a transparent pixel or to the frame edge, n times."""
    if n <= 0:
        return rgba
    out = rgba.copy()
    keep = ndimage.binary_erosion(rgba[..., 3] > 0, structure=CROSS, iterations=n, border_value=0)
    out[..., 3] = np.where(keep, out[..., 3], 0)
    return out


def finish(rgba, key, loose, tight, mode, f=None, size=None, erode_px=1, name="frame"):
    small = downscale(composite(rgba, key), mode, f, size, name)
    out = erode(matte(small, key, loose, tight, despill_px=1, name=name), erode_px)
    if not (out[..., 3] > 0).any():
        raise ClipError(f"{name}: no opaque pixel left at the final scale {out.shape[1]}x{out.shape[0]} after erode "
                        f"{erode_px}; the figure is too thin for this size")
    return out


def build_palette(frame_lists, n=32, merge=0.04):
    px = [f[..., :3][f[..., 3] > 0] for frames in frame_lists for f in frames]
    px = [p for p in px if len(p)]
    if not px:
        raise ClipError("no opaque pixel to build a palette from")
    return palettes.build(np.concatenate(px), n, merge)


def assign(frames, pal, hold=0.02):
    return palettes.assign(frames, pal, hold)
