#!/usr/bin/env python3
"""WI 2882 route (2) inputs: each direction's mannequin still coloured by body part, the same rule in every view, so the
eight are one design by construction. Each figure pixel (cliptools matte) takes the part of its nearest skeleton
segment from the still's own keypoints.json (control_render, COCO-18), coloured to WI 2784's A_left_s2:
head -> steel; torso, top 30% of neck-to-hips -> blue cowl; rest of torso -> mail; hips band -> brown belt; upper arm and
forearm -> mail, the last 15% of the forearm -> grey skin (hand); thigh and upper shin -> tan; lower 55% of the shin and
below -> brown boots. On pure magenta.  colour_still.py OUTDIR   (cliptools venv)"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "cliptools"))
import matte as M  # noqa: E402

DIRS = ["down", "down_left", "left", "up_left", "up", "up_right", "right", "down_right"]
C = {"steel": (150, 156, 162), "blue": (48, 98, 160), "mail": (92, 96, 102), "skin": (200, 200, 198),
     "belt": (122, 72, 36), "tan": (214, 180, 120), "boots": (110, 62, 30)}
here = Path(__file__).resolve().parents[1]
src = here.parent / "wi2784/renders/walk"


def seg_dist(px, a, b):
    ab = b - a
    t = np.clip(((px - a) @ ab) / max(ab @ ab, 1e-6), 0, 1)
    return np.linalg.norm(px - (a + t[:, None] * ab), axis=1), t


def main():
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    for d in DIRS:
        rgb = np.asarray(Image.open(src / d / "still/mannequin.png").convert("RGB"))
        fig = M.matte(rgb)[..., 3] > 0
        P = {p["name"]: np.array([p["x"], p["y"]]) for p in json.load(open(src / d / "still/keypoints.json"))["points"]}
        face = [P[n] for n in ("nose", "right eye", "left eye", "right ear", "left ear") if n in P]
        head = np.mean(face, axis=0)
        hips = (P["right hip"] + P["left hip"]) / 2
        segs = [("head", P["neck"], head + (head - P["neck"]) * 0.6), ("torso", P["neck"], hips),
                ("arm", P["right shoulder"], P["right elbow"]), ("arm", P["left shoulder"], P["left elbow"]),
                ("fore", P["right elbow"], P["right wrist"]), ("fore", P["left elbow"], P["left wrist"]),
                ("thigh", P["right hip"], P["right knee"]), ("thigh", P["left hip"], P["left knee"]),
                ("shin", P["right knee"], P["right ankle"]), ("shin", P["left knee"], P["left ankle"]),
                ("shoulders", P["right shoulder"], P["left shoulder"]), ("hips", P["right hip"], P["left hip"])]
        ys, xs = np.nonzero(fig)
        px = np.stack([xs, ys], 1).astype(float)
        dist, ts = zip(*[seg_dist(px, a, b) for _, a, b in segs])
        k = np.argmin(np.stack(dist), axis=0)
        t = np.stack(ts)[k, np.arange(len(k))]
        img = np.zeros_like(rgb); img[:] = (255, 0, 255)
        tor = np.linalg.norm(hips - P["neck"])
        for i, (name, a, b) in enumerate(segs):
            sel = k == i
            tt = t[sel]
            if name == "head":
                col = np.tile(C["steel"], (sel.sum(), 1))
            elif name in ("torso", "shoulders", "hips"):
                along = ((px[sel] - P["neck"]) @ (hips - P["neck"])) / max(tor ** 2, 1e-6)
                col = np.where((along < 0.30)[:, None], C["blue"], np.where((along > 0.90)[:, None], C["belt"], C["mail"]))
            elif name == "arm":
                col = np.tile(C["mail"], (sel.sum(), 1))
            elif name == "fore":
                col = np.where((tt > 0.85)[:, None], C["skin"], C["mail"])
            elif name == "thigh":
                col = np.tile(C["tan"], (sel.sum(), 1))
            else:
                col = np.where((tt > 0.45)[:, None], C["boots"], C["tan"])
            img[ys[sel], xs[sel]] = col
        Image.fromarray(img).save(out / f"col_{d}.png")
        print(d, int(fig.sum()))


main()
