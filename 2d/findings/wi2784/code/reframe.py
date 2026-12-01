#!/usr/bin/env python3
"""WI 2784 arm (c) inputs: each seed-2 anchor's figure scaled to its mannequin still's height and placed on its foot line
and centre, on pure magenta (255, 0, 255), so the Animate reference is framed like its driving video.

  reframe.py <wi2784 findings dir>   (cliptools venv)   -> anchors_c/anchor_<dir>.png and reframe.json
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

D = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(D.parents[1] / "cliptools"))
import matte as M  # noqa: E402

DIRS = ["down", "down_left", "left", "up_left", "up", "up_right", "right", "down_right"]
out = D / "anchors_c"
out.mkdir(exist_ok=True)
rep = {}
for di in DIRS:
    a = M.matte(np.asarray(Image.open(next((D / "anchors" / f"A_{di}_s2").glob("*.png"))).convert("RGB")))
    m = M.matte(np.asarray(Image.open(D / "renders/walk" / di / "still/mannequin.png").convert("RGB")))
    ys, xs = np.nonzero(a[..., 3]); my, mx = np.nonzero(m[..., 3])
    crop = Image.fromarray(a[ys.min():ys.max() + 1, xs.min():xs.max() + 1])
    s = (my.max() - my.min() + 1) / (ys.max() - ys.min() + 1)
    crop = crop.resize((max(1, round(crop.width * s)), max(1, round(crop.height * s))), Image.LANCZOS)
    al = np.asarray(crop)[..., 3]
    crop.putalpha(Image.fromarray(np.where(al >= 128, 255, 0).astype(np.uint8)))
    canvas = Image.new("RGBA", (480, 832), (255, 0, 255, 255))
    cx = (mx.min() + mx.max()) / 2
    x0, y0 = round(cx - crop.width / 2), my.max() + 1 - crop.height
    canvas.alpha_composite(crop, (x0, y0))
    canvas.convert("RGB").save(out / f"anchor_{di}.png")
    rep[di] = {"scale": round(float(s), 4), "placed_at": [x0, int(y0)], "size": [crop.width, crop.height]}
(out / "reframe.json").write_text(json.dumps(rep, indent=1))
print(json.dumps(rep))
