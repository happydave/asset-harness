"""QC metrics for a clip. Each reports its value, the per-frame values behind it and the counts it rests on, and
refuses inputs it cannot measure."""
import numpy as np
from scipy import ndimage

from clipio import ClipError
from register import bbox
from vendor.comfy_sprite_lab import palette as palettes

EIGHT = np.ones((3, 3), bool)


def check_frames(frames, names=None):
    """Starting conditions shared by every metric."""
    names = names or [f"frame {i}" for i in range(len(frames))]
    if not frames:
        raise ClipError("no frames to measure")
    size = frames[0].shape[:2]
    for f, n in zip(frames, names):
        if f.shape[:2] != size:
            raise ClipError(f"{n}: size differs from the first frame's")
        if not (f[..., 3] > 0).any():
            raise ClipError(f"{n}: no opaque pixel")


def flicker(frames, loop=True):
    """Share of opaque pixels going A -> B -> A over three consecutive frames. Loops wrap (the vendored rule gives
    the value); one-shots do not. per_triple holds each triple's blinks and opaque pixels. Not applicable on frames
    with more than 256 distinct colours."""
    opaque = np.concatenate([f[..., :3][f[..., 3] > 0] for f in frames])
    distinct = int(len(np.unique(opaque, axis=0)))
    base = {"frames": len(frames), "opaque_pixels": int(len(opaque)), "distinct_colours": distinct, "loop": loop}
    if distinct > 256:
        return {**base, "value": None, "status": "not applicable (unquantised)"}
    n = len(frames)
    starts = range(n) if loop and n >= 3 else range(n - 2)
    per = []
    for i in starts:
        a, b, c = frames[i], frames[(i + 1) % n], frames[(i + 2) % n]
        op = (a[..., 3] > 0) & (b[..., 3] > 0) & (c[..., 3] > 0)
        ab = (a[..., :3] != b[..., :3]).any(-1); ac = (a[..., :3] != c[..., :3]).any(-1)
        per.append({"start": i, "blinks": int((op & ab & ~ac).sum()), "opaque": int(op.sum())})
    total = sum(t["opaque"] for t in per)
    if total == 0:
        return {**base, "value": None, "per_triple": per, "status": "not measured (no three consecutive frames)"}
    value = float(palettes.flicker(frames)) if loop else sum(t["blinks"] for t in per) / total
    return {**base, "value": value, "per_triple": per, "status": "measured"}


def absent_colours(frames, anchor, tau=0.08, n=32, merge=0.04):
    """Per frame, the share of opaque pixels farther than tau (OKLab) from every colour of the anchor's palette."""
    pal = palettes.build(anchor[..., :3][anchor[..., 3] > 0], n, merge)
    plab = palettes.srgb_to_oklab(pal)
    shares = []
    for f in frames:
        lab = palettes.srgb_to_oklab(f[..., :3][f[..., 3] > 0])
        d = np.sqrt(((lab[:, None] - plab[None]) ** 2).sum(-1)).min(1)
        shares.append(float((d > tau).mean()))
    return {"value": max(shares), "per_frame": shares, "tau": tau, "anchor_palette_size": int(len(pal)),
            "frames": len(frames), "opaque_pixels": int(sum((f[..., 3] > 0).sum() for f in frames)), "status": "measured"}


def heights(frames):
    out = []
    for f in frames:
        b = bbox(f[..., 3])
        out.append(b[3] - b[1] + 1)
    return out


def wobble(frames, period=None):
    """Height ratio of frames one period apart (same gait phase); without a period, the pose-confounded range."""
    h = heights(frames)
    base = {"per_frame_height": h, "frames": len(h), "period": period}
    if period:
        if len(h) <= period:
            return {**base, "value": None, "status": "not measured (no frame has a partner a cycle later)"}
        r = [abs(h[t + period] / h[t] - 1) for t in range(len(h) - period)]
        return {**base, "value": max(r), "per_pair": r, "status": "measured"}
    return {**base, "value": (max(h) - min(h)) / float(np.median(h)), "status": "range; pose-confounded"}


def foot_slide(frames):
    """Horizontal drift of contacts on the ground line between consecutive frames, as a share of the figure height."""
    h = float(np.median(heights(frames)))
    ground = max(bbox(f[..., 3])[3] for f in frames)
    band = max(1, round(0.01 * h))
    contacts = []
    for f in frames:
        m = np.zeros(f.shape[:2], bool)
        m[ground - band:ground + 1] = f[ground - band:ground + 1, :, 3] > 0
        lab, k = ndimage.label(m, structure=EIGHT)
        contacts.append([float(np.nonzero(lab == i)[1].mean()) for i in range(1, k + 1)])
    dx = []
    for a, b in zip(contacts, contacts[1:]):
        for xa in a:
            if b:
                xb = min(b, key=lambda x: abs(x - xa))
                if abs(xb - xa) <= h / 4:
                    dx.append((xb - xa) / h)
    base = {"ground_row": int(ground), "band_rows": band, "figure_height": h, "contacts_per_frame": [len(c) for c in contacts],
            "matched_pairs": len(dx), "frames": len(frames)}
    if not dx:
        return {**base, "value": None, "status": "not measured (no matched contact pairs)"}
    return {**base, "value": float(np.mean(np.abs(dx))), "max": float(np.max(np.abs(dx))),
            "signed_mean": float(np.mean(dx)), "per_pair": dx, "status": "measured"}
