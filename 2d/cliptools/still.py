"""Soft cut-out of one still picture by the colour of its own ground.

A picture asked for on a key colour comes back on a ground that is only near it, shaded across the frame and often with a
cast shadow on it. The ground is therefore read from the picture as a field, and each pixel's alpha is 1 minus the share
of that field's key excess it still shows. A shadow is ground: a broad, smooth area in the ground's own hue.
"""
import numpy as np
from scipy import ndimage

from clipio import ClipError

KEYS = ("magenta", "green", "blue")
RING_PX, RING_PX_MIN = 16, 4
MIN_EXCESS = 30           # below this the ground is not the key colour asked for
RING_IS_GROUND = 0.4      # a ring pixel is ground at this share of the ring's median excess
MIN_RING = 0.9
CLEAR, OPAQUE = 8, 247    # alpha at or below, at or above
BLEED_PX, INNER_PX = 8, 6

_SEEN_CLEAR = 0.90        # a pixel showing this share of the ground's excess is ground
_SEEN_EDGE = 0.05         # and one showing this little is all subject, near the subject's edge
_SEEN_INSIDE = 0.25       # deeper inside, a subject colour may lean this far to the key and stay opaque,
_SEEN_THROUGH = 0.50      # and from here on it is see-through as an edge is
_EDGE_PX = 3
EIGHT, SEVEN = np.ones((3, 3), bool), np.ones((7, 7), bool)


def key_excess(a, key):
    """How far each pixel leans to the key colour."""
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    if key == "magenta":
        return np.minimum(r, b) - g
    if key == "green":
        return g - np.maximum(r, b)
    if key == "blue":
        return b - np.maximum(r, g)
    raise ClipError(f"unknown key {key!r}; use one of {sorted(KEYS)}")


def _ring(h, w):
    px = max(RING_PX_MIN, min(RING_PX, min(h, w) // 16))
    ring = np.ones((h, w), bool)
    ring[px:-px, px:-px] = False
    return ring


def _basis(h, w):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    x, y = x / w * 2 - 1, y / h * 2 - 1
    return np.stack([np.ones_like(x), x, y, x * x, y * y, x * y], -1)


def _fit(a, sel, basis):
    idx = np.flatnonzero(sel)
    idx = idx[::max(1, len(idx) // 20000)]
    co, *_ = np.linalg.lstsq(basis.reshape(-1, 6)[idx], a.reshape(-1, 3)[idx], rcond=None)
    return basis @ co.astype(np.float32)


def _shade_of(a, e, field, key):
    """(strict, loose, s, seen): where a pixel is the field's own hue at another brightness s, by two tolerances, and the
    share of the field's key excess it shows."""
    s = (a * field).sum(-1) / np.maximum((field * field).sum(-1), 1)
    off = np.linalg.norm(a - s[..., None] * field, axis=-1)
    seen = e / np.maximum(key_excess(field, key), 1)
    hue = (s < 1.6) & (seen > 0.6 * s)
    return hue & (off < 18) & (s > 0.3), hue & (off < 28) & (s > 0.25), s, seen


def _step(v):
    v = ndimage.uniform_filter(v, 3)
    return ndimage.maximum_filter(v, 3) - ndimage.minimum_filter(v, 3)


def _plain_ground(a, e, field, key):
    """Unmixed ground: the field's hue over an area at least 7 px across, with no step in brightness or in key excess, and
    the narrow strips beside it. A subject's antialiased edge is a step, and so is a thin dark line. A dark area that no
    ground leads to is a surface reflecting the ground, not a shadow."""
    strict, loose, s, seen = _shade_of(a, e, field, key)
    step = np.maximum(_step(s), _step(seen))
    wide = ndimage.binary_opening(strict & (step < 0.10), SEVEN)
    lab, n = ndimage.label(strict, EIGHT)
    if n:
        lit = ndimage.median(s, lab, np.arange(n + 1)) > 0.5
        lit[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = True
        wide &= lit[lab]
    return ndimage.binary_dilation(wide, EIGHT, iterations=6, mask=loose & (step < 0.14))


def _spread(a, sel, fallback):
    """The colours at `sel` carried over the whole picture: near them their local mean, far from them the fallback."""
    out, left = np.zeros_like(a), np.ones(a.shape[:2], np.float32)
    for sigma in (3, 12, 48):
        w = ndimage.gaussian_filter(sel.astype(np.float32), sigma)
        mean = np.stack([ndimage.gaussian_filter(a[..., c] * sel, sigma) for c in range(3)], -1) / np.maximum(w, 1e-6)[..., None]
        take = left * np.clip(w / 0.2, 0, 1)
        out += take[..., None] * mean
        left = left - take
    return out + left[..., None] * fallback


def ground_field(a, e, key, ring_ground):
    """(field, plain): the ground's colour at every pixel, and where the picture shows it unmixed."""
    basis = _basis(*e.shape)
    field = _fit(a, ring_ground, basis)
    for _ in range(3):
        plain = _plain_ground(a, e, field, key)
        if plain.sum() < 200:
            break
        s = _shade_of(a, e, field, key)[2]
        lit = plain & (np.abs(s - 1) < 0.15)
        field = _fit(a, lit if lit.sum() >= 200 else ring_ground, basis)
    plain = _plain_ground(a, e, field, key)
    return _spread(a, plain, field), plain


def _nearest(colour, sel):
    _, (iy, ix) = ndimage.distance_transform_edt(~sel, return_indices=True)
    return colour[iy, ix]


def cut(rgb, key, min_ring=MIN_RING, name="picture", strip_lean=False):
    """(H, W, 3) uint8 -> ((H, W, 4) uint8, report). Refuses a picture whose ground is not the key or is hidden.
    `strip_lean` takes every lean to the key out of the subject too, which is the ground reflected in its surface."""
    a = np.asarray(rgb)[..., :3].astype(np.float32)
    h, w = a.shape[:2]
    e = key_excess(a, key)
    if min(h, w) < 4 * RING_PX_MIN:
        raise ClipError(f"{name}: {w}x{h} is too small to read a ground from; {4 * RING_PX_MIN} px a side at least")
    ring = _ring(h, w)
    median = np.median(a[ring], 0)
    excess = float(np.median(e[ring]))
    seen_as = "rgb({:.0f}, {:.0f}, {:.0f})".format(*median)
    if excess < MIN_EXCESS:
        raise ClipError(f"{name}: the ground is not {key}: its median is {seen_as}, a key excess of {excess:.0f} where "
                        f"{MIN_EXCESS} is needed")
    ring_ground = ring & (e >= RING_IS_GROUND * excess)
    share = float(ring_ground.sum() / ring.sum())
    if share < min_ring:
        raise ClipError(f"{name}: the subject touches the frame: {share:.1%} of the outer ring is {key} ground "
                        f"{seen_as}, where {min_ring:.0%} is needed")

    field, plain = ground_field(a, e, key, ring_ground)
    # The dimmest ground within 3 px, so the line between a shadow and lit ground is not read as subject.
    ref = np.maximum(ndimage.minimum_filter(key_excess(field, key), 7), 8)
    seen = e / ref
    alpha = np.clip((_SEEN_CLEAR - seen) / (_SEEN_CLEAR - _SEEN_EDGE), 0, 1)
    alpha[plain] = 0
    inside = ndimage.distance_transform_edt(alpha * 255 > CLEAR) > _EDGE_PX
    own = np.where(inside, np.clip((_SEEN_THROUGH - seen) / (_SEEN_THROUGH - _SEEN_INSIDE), 0, 1), 0)
    alpha += own * (1 - alpha)

    colour = (a - (1 - alpha[..., None]) * field) / np.maximum(alpha, 0.1)[..., None]
    colour = np.clip(colour, 0, 255)
    spill = (1 if strip_lean else 1 - own) * np.maximum(key_excess(colour, key), 0)
    for c in {"magenta": (0, 2), "green": (1,), "blue": (2,)}[key]:
        colour[..., c] -= spill

    A = np.round(alpha * 255).astype(np.uint8)
    A[A <= CLEAR] = 0
    if not A.any():
        raise ClipError(f"{name}: nothing is left of the picture once its {key} ground {seen_as} is removed")
    peak = ndimage.maximum_filter(A, 5)
    solid = (A > 0) & (A >= np.minimum(128, 0.9 * peak))
    faint = (A > 0) & (A < 48) & ~solid
    near = ndimage.distance_transform_edt(~(A > 0)) <= BLEED_PX
    src = _nearest(colour, solid)
    colour[faint] = src[faint]
    bleed = (A == 0) & near
    colour[bleed] = src[bleed]
    colour[(A == 0) & ~near] = 0
    out = np.dstack([np.round(colour).astype(np.uint8), A])
    return out, {"key": key, "strip_lean": strip_lean, "ground": {"median": [int(round(v)) for v in median], "median_excess": round(excess, 1),
                                        "spread": round(float(np.percentile(np.linalg.norm(a[ring] - median, axis=-1), 99)), 1),
                                        "ring_share": round(share, 4)}, **shares(A)}


def shares(A):
    """Shares of an alpha channel. `inner_partial` is the partial pixels more than INNER_PX from any clear pixel, as a
    share of all that are not clear: high for glass, and for a subject that wears the key colour."""
    clear, opaque = A <= CLEAR, A >= OPAQUE
    partial = ~clear & ~opaque
    deep = ndimage.distance_transform_edt(~clear) > INNER_PX if clear.any() else np.ones(A.shape, bool)
    return {"clear": round(float(clear.mean()), 4), "partial": round(float(partial.mean()), 4),
            "opaque": round(float(opaque.mean()), 4),
            "inner_partial": round(float((partial & deep).sum() / max((~clear).sum(), 1)), 4)}
