"""Cut a subject off a light, plain ground such as white, with soft edges and no model.

For a picture that was already made on white. One still to be made belongs on a key colour (`still.py`): on white, a
highlight and a gap look the same, so each gap the subject encloses has to be named by a point in it.
"""
import numpy as np
from scipy import ndimage

from clipio import ClipError
from still import BLEED_PX, _basis, _fit, _ring, _step

LIGHT = 225               # a frame-edge pixel this light in every channel may be ground
MIN_RING = 0.4            # share of the frame's edge that must be ground
OPEN = 0.001              # light ground at the frame's edge covers this share of the picture; less is a highlight
SPECK = 0.002             # a piece smaller than this share of the largest is not the subject
_FLAT = 14                # how far ground may stand from the field, in any channel
_HUE = 20                 # how far a shaded ground pixel may stand from the field's hue
_GAP_SHADE = 0.70         # a named gap may be shaded down to this
_DEEP_SHADE = 0.45        # and shadow on open ground down to this, where it is smooth
_SMOOTH = 0.05
_LIKE = 20                # beside the subject, ground is what stands this close to the ground next to it
_GROW_PX = 6
_EDGE_PX = 2.5            # deeper inside than this the subject is opaque
_REACH_PX = 3             # an edge pixel takes the subject's colour from within this distance
_MIN_CONTRAST = 25
EIGHT = np.ones((3, 3), bool)


def _touching(mask, seed):
    """The 8-connected parts of `mask` that hold a pixel of `seed`."""
    labels, _ = ndimage.label(mask, EIGHT)
    hit = np.unique(labels[seed & mask])
    return np.isin(labels, hit[hit > 0])


def _ground(a, gaps):
    """The ground, and what the frame's edge shows of it."""
    h, w = a.shape[:2]
    ring, basis = _ring(h, w), _basis(h, w)
    light = ring & (a.min(-1) > LIGHT)
    share = light.sum() / ring.sum()
    if share < MIN_RING:
        raise ClipError(f"only {share:.0%} of the frame's edge is light ground (need {MIN_RING:.0%})")
    frame = np.zeros((h, w), bool)
    frame[0] = frame[-1] = frame[:, 0] = frame[:, -1] = True
    field = _fit(a, light, basis)
    field = _fit(a, _touching(np.abs(a - field).max(-1) < _FLAT, frame), basis)

    flat = np.abs(a - field).max(-1) < _FLAT
    shade = (a * field).sum(-1) / np.maximum((field * field).sum(-1), 1)
    hue = np.linalg.norm(a - shade[..., None] * field, axis=-1) < _HUE
    lit = hue & (shade > _GAP_SHADE)
    shadow = hue & (shade > _DEEP_SHADE) & (shade < 1.05) & (_step(shade) < _SMOOTH)
    # Shadow is reached from the light ground, never from the frame's edge: a smooth grey part may run off the frame.
    labels, n = ndimage.label(_touching(flat, frame), EIGHT)
    wide = 1 + np.flatnonzero(ndimage.sum(labels > 0, labels, range(1, n + 1)) >= OPEN * h * w)
    ground = _touching(flat | shadow, np.isin(labels, wide))
    for x, y in gaps:
        if not (0 <= x < w and 0 <= y < h):
            raise ClipError(f"gap point ({x}, {y}) is off the picture, which is {w}x{h}")
        if ground[y, x]:
            raise ClipError(f"gap point ({x}, {y}) is on open ground already")
        if not lit[y, x]:
            raise ClipError(f"gap point ({x}, {y}) is not on light ground")
        seed = np.zeros((h, w), bool)
        seed[y, x] = True
        ground = ground | _touching(lit & ~ground, seed)
    for _ in range(_GROW_PX):
        rim = ndimage.binary_dilation(ground, EIGHT) & ~ground & hue
        ground = ground | (rim & (np.linalg.norm(a - _near_ground(a, ground), axis=-1) < _LIKE))
    return ground, float(share)


def _drop_specks(ground):
    labels, n = ndimage.label(~ground, EIGHT)
    if not n:
        raise ClipError("nothing is left: the whole picture reads as ground")
    size = ndimage.sum(~ground, labels, range(1, n + 1))
    return ~np.isin(labels, 1 + np.flatnonzero(size >= SPECK * size.max()))


def _near_ground(a, clear):
    """The ground's colour beside each pixel, shadow included."""
    weight = np.maximum(ndimage.uniform_filter(clear.astype(np.float32), 5), 1e-3)
    mean = np.stack([ndimage.uniform_filter(np.where(clear, a[..., c], 0), 5) / weight for c in range(3)], -1)
    y, x = ndimage.distance_transform_edt(~clear, return_distances=False, return_indices=True)
    return mean[y, x]


def _furthest(a, away):
    """(colour, distance) of the pixel near each one that stands furthest from the ground: the subject unmixed."""
    h, w = away.shape
    padded = np.pad(away, _REACH_PX)
    best, colour = np.full((h, w), -1, np.float32), a.copy()
    for dy in range(-_REACH_PX, _REACH_PX + 1):
        for dx in range(-_REACH_PX, _REACH_PX + 1):
            if dy * dy + dx * dx > _REACH_PX ** 2 + 1:
                continue
            there = padded[_REACH_PX + dy:_REACH_PX + dy + h, _REACH_PX + dx:_REACH_PX + dx + w]
            better = there > best
            y, x = np.nonzero(better)
            best[better] = there[better]
            colour[better] = a[np.clip(y + dy, 0, h - 1), np.clip(x + dx, 0, w - 1)]
    return colour, best


def cut_plain(rgb, gaps=()):
    """(RGBA, report) of an RGB picture on a light plain ground. `gaps` holds an (x, y) in each enclosed gap to clear."""
    a = np.asarray(rgb)[..., :3].astype(np.float32)
    ground, share = _ground(a, gaps)
    ground = _drop_specks(ground)
    clear = ndimage.binary_erosion(ground, EIGHT, iterations=2, border_value=1)
    near = _near_ground(a, clear)
    colour, contrast = _furthest(a, np.linalg.norm(a - near, axis=-1))
    alpha = np.clip(((a - near) * (colour - near)).sum(-1) / np.maximum(((colour - near) ** 2).sum(-1), 1), 0, 1)
    alpha[contrast < _MIN_CONTRAST] = 0
    alpha[ndimage.binary_erosion(ground, EIGHT, border_value=1)] = 0
    alpha[ndimage.distance_transform_edt(~ground) > _EDGE_PX] = 1
    alpha[alpha > 0.93] = 1
    alpha[alpha < 0.04] = 0

    solid = alpha == 1
    if not solid.any():
        raise ClipError("nothing solid is left of the subject")
    edge = (alpha > 0) & ~solid
    out = a.copy()
    out[edge] = (a[edge] - (1 - alpha[edge, None]) * near[edge]) / np.maximum(alpha[edge, None], 0.1)
    far, (y, x) = ndimage.distance_transform_edt(~solid, return_indices=True)
    faint = alpha < 0.35
    out[faint] = a[y, x][faint]
    out[(alpha == 0) & (far > BLEED_PX)] = 0
    rgba = np.dstack([np.clip(out, 0, 255), alpha * 255]).round().astype(np.uint8)
    return rgba, {"ground_ring": round(share, 3), "gaps": [list(g) for g in gaps],
                  "opaque": round(float(solid.mean()), 4), "partial": round(float(edge.mean()), 4)}
