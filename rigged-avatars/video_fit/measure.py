"""WI 2789 spike: foot slide, joint jitter and loop closure for a clip's joint positions.

  measure.py CLIP.(npz|json) --rig game_engine|keyed [--fps 16] [--controls] [--json OUT.json]

Units are leg lengths (thigh head to ankle at frame 0) so rigs of different size compare. Z is up.
- foot slide: on contact frames (a foot's lowest point within 3% of a leg length of the clip's ground), the mean
  horizontal speed of the foot's points away from the clip's treadmill velocity (the median contact velocity:
  zero for a clip that travels, the belt speed for one in place), in leg lengths per second;
- jitter: the 95th percentile of joint jerk (third difference) in leg lengths per second cubed;
- loop closure: first against last frame, mean joint distance in leg lengths, and the same for velocity (leg/s).
--controls adds two copies that must fail: a sliding copy (the whole body swayed 6% of a leg length back and forth
at the stride frequency) and a noisy copy (2 cm of noise per joint per frame, scaled to the rig).
"""
import argparse
import json

import numpy as np

FEET = {
    "game_engine": {"l": [("foot_l", "head"), ("ball_l", "head"), ("ball_l", "tail")],
                    "r": [("foot_r", "head"), ("ball_r", "head"), ("ball_r", "tail")],
                    "leg": [("thigh_l", "head"), ("foot_l", "head")]},
    "keyed": {"l": [("foot.L", "head"), ("foot.L", "tail")], "r": [("foot.R", "head"), ("foot.R", "tail")],
              "leg": [("thigh.L", "head"), ("foot.L", "head")]},
}


def load(path):
    if path.endswith(".json"):
        d = json.load(open(path))
        return np.array(d["heads"]), np.array(d["tails"]), list(d["names"]), d.get("fps")
    d = np.load(path)
    return d["heads"], d["tails"], [str(x) for x in d["names"]], None


def point(heads, tails, names, spec):
    b, end = spec
    i = names.index(b)
    return (heads if end == "head" else tails)[:, i]


def measure(heads, tails, names, fps, rig):
    spec = FEET[rig]
    leg = float(np.linalg.norm(point(heads, tails, names, spec["leg"][0])[0] - point(heads, tails, names, spec["leg"][1])[0]))
    feet = {k: np.stack([point(heads, tails, names, p) for p in spec[k]], 1) for k in ("l", "r")}   # [T, k, 3]
    lows = np.concatenate([feet["l"][..., 2], feet["r"][..., 2]], 1)
    ground = np.percentile(lows, 2)
    contact, vel = {}, {}
    for k, f in feet.items():
        low = f[..., 2].min(1)
        contact[k] = low < ground + 0.03 * leg
        c = f[..., :2].mean(1)
        vel[k] = np.gradient(c, axis=0) * fps                                   # [T, 2]
    allv = np.concatenate([vel[k][contact[k]] for k in feet])
    tread = np.median(allv, 0) if len(allv) else np.zeros(2)
    dev = np.concatenate([np.linalg.norm(vel[k][contact[k]] - tread, axis=1) for k in feet])
    slide = float(dev.mean() / leg) if len(dev) else float("nan")
    joints = np.concatenate([heads, tails], 1)
    jerk = np.linalg.norm(np.diff(joints, 3, axis=0), axis=-1) * fps ** 3 / leg
    jitter = float(np.percentile(jerk, 95))
    loop_pos = float(np.linalg.norm(joints[0] - joints[-1], axis=-1).mean() / leg)
    v0 = (joints[1] - joints[0]) * fps
    v1 = (joints[-1] - joints[-2]) * fps
    loop_vel = float(np.linalg.norm(v0 - v1, axis=-1).mean() / leg)
    return {"frames": int(len(heads)), "fps": fps, "leg_m": round(leg, 3),
            "contact_share": round(float(np.mean([contact[k].mean() for k in feet])), 3),
            "tread_leg_per_s": round(float(np.linalg.norm(tread) / leg), 3),
            "foot_slide": round(slide, 4), "jitter_p95": round(jitter, 2),
            "loop_pos": round(loop_pos, 4), "loop_vel": round(loop_vel, 4)}


def smooth(x, sigma):
    """Gaussian filter along time, edges reflected; the clip's own first and last frames stay its ends."""
    r = int(3 * sigma + 0.5)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    pad = np.concatenate([x[r:0:-1], x, x[-2:-r - 2:-1]], 0)
    out = np.zeros_like(x)
    for i, w in enumerate(k):
        out += w * pad[i:i + len(x)]
    return out


def controls(heads, tails, names, fps, rig):
    T = len(heads)
    rng = np.random.default_rng(0)
    spec = FEET[rig]
    leg = float(np.linalg.norm(point(heads, tails, names, spec["leg"][0])[0] - point(heads, tails, names, spec["leg"][1])[0]))
    sway = 0.06 * leg * np.sin(2 * np.pi * np.arange(T) / max(T - 1, 1) * 2)
    off = np.zeros((T, 1, 3))
    off[:, 0, 1] = sway
    noise_h = rng.normal(0, 0.02 * leg / 0.8, heads.shape)
    noise_t = rng.normal(0, 0.02 * leg / 0.8, tails.shape)
    return {"control_slide": measure(heads + off, tails + off, names, fps, rig),
            "control_noise": measure(heads + noise_h, tails + noise_t, names, fps, rig)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clip")
    ap.add_argument("--rig", required=True, choices=sorted(FEET))
    ap.add_argument("--fps", type=float)
    ap.add_argument("--controls", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--smooth", type=float, default=0.0,
                    help="Gaussian temporal filter on joint positions, sigma in frames (0: none); reported, applied to "
                         "every clip compared alike")
    a = ap.parse_args()
    heads, tails, names, fps = load(a.clip)
    fps = a.fps or fps
    if a.smooth > 0:
        heads, tails = smooth(heads, a.smooth), smooth(tails, a.smooth)
    res = {"clip": a.clip, "smooth_sigma_frames": a.smooth, **measure(heads, tails, names, fps, a.rig)}
    if a.controls:
        res.update(controls(heads, tails, names, fps, a.rig))
    print(json.dumps(res, indent=1))
    if a.json:
        open(a.json, "w").write(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
