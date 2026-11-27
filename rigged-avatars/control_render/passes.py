"""Pixel encodings for the control passes and the skeleton rasteriser. NumPy only, shared by Blender and checks."""
import numpy as np


def clip_range(depth_arrays, margin=0.02):
    """(near, far, z_min, z_max) over every array given, widened by `margin` of the range on each side. Called once per
    clip and camera with every rendered frame's vertex depths, so all frames share one encoding."""
    lo = min(float(np.min(a)) for a in depth_arrays)
    hi = max(float(np.max(a)) for a in depth_arrays)
    pad = margin * (hi - lo)
    return lo - pad, hi + pad, lo, hi


def encode_depth(z, figure, near, far):
    """16-bit depth, near = white: round(65535 (far - z) / (far - near)) clamped to 1..65535 on figure pixels, 0 elsewhere."""
    v = np.rint(65535.0 * (far - np.asarray(z, float)) / (far - near))
    v = np.clip(v, 1, 65535)
    return np.where(figure, v, 0).astype(np.uint16)


def encode_normal(n, figure):
    """Camera-space unit normals (+X right, +Y up, +Z toward the camera) -> round((n + 1) / 2 x 255); background 0."""
    n = np.asarray(n, float)
    n = n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-12)
    v = np.rint((n + 1.0) / 2.0 * 255.0).clip(0, 255)
    return np.where(figure[..., None], v, 0).astype(np.uint8)


def composite_key(rgba, key):
    """Straight-alpha RGBA floats in 0..1 over a flat key colour -> uint8 RGB. Alpha 0 gives the key exactly."""
    a = np.clip(rgba[..., 3:4], 0, 1)
    out = rgba[..., :3] * 255.0 * a + np.asarray(key, float) * (1 - a)
    return np.rint(out).clip(0, 255).astype(np.uint8)


def limb_width(height):
    return max(2, round(height / 80))


def _segment_mask(h, w, p, q, radius):
    x0, x1 = int(max(0, np.floor(min(p[0], q[0]) - radius))), int(min(w, np.ceil(max(p[0], q[0]) + radius) + 1))
    y0, y1 = int(max(0, np.floor(min(p[1], q[1]) - radius))), int(min(h, np.ceil(max(p[1], q[1]) + radius) + 1))
    if x0 >= x1 or y0 >= y1:
        return None
    ys, xs = np.mgrid[y0:y1, x0:x1]
    cx, cy = xs + 0.5, ys + 0.5                       # pixel centres, origin at the top-left corner
    d = np.subtract(q, p, dtype=float); L2 = float(d @ d)
    t = np.zeros_like(cx) if L2 == 0 else np.clip(((cx - p[0]) * d[0] + (cy - p[1]) * d[1]) / L2, 0, 1)
    dist = np.hypot(cx - (p[0] + t * d[0]), cy - (p[1] + t * d[1]))
    return (slice(y0, y1), slice(x0, x1)), dist <= radius


def draw_skeleton(points, visible, limbs, colours, height, width):
    """Black (H, W, 3) uint8: limbs as lines of width w in colour x 0.6 in limb order, then joints as discs of radius
    0.6 w in point order. Pixel (x, y) has its centre at (x + 0.5, y + 0.5), y downward. Hidden points draw nothing,
    and neither do limbs touching them."""
    img = np.zeros((height, width, 3), np.uint8)
    w = limb_width(height)
    for i, (a, b) in enumerate(limbs):
        if visible[a] and visible[b]:
            m = _segment_mask(height, width, points[a], points[b], w / 2)
            if m:
                img[m[0]][m[1]] = [int(c * 0.6) for c in colours[i]]
    for i, p in enumerate(points):
        if visible[i]:
            m = _segment_mask(height, width, p, p, 0.6 * w)
            if m:
                img[m[0]][m[1]] = colours[i]
    return img
