"""WI 2789 spike: sheets to look at.

  viz.py overlay CLIP.npz FIT.npz OUT.png [--every 6]   target foreground red, fitted render green, both yellow,
                                                         with the fitted skeleton drawn in white
  viz.py side FIT.npz OUT.png [--every 6]               the fitted skeleton seen from the front (+Y view) and
                                                         from above, to show what one camera cannot
"""
import argparse

import numpy as np
from PIL import Image, ImageDraw


def project(p, cam):
    s, u0, v0 = cam
    return u0 + s * p[..., 1], v0 - s * p[..., 2]


def overlay(clip, fit, out, every):
    c, f = np.load(clip), np.load(fit)
    masks = c["masks"].sum(1).clip(0, 1)
    sil = f["sil"].astype(np.float32) / 255
    heads, tails, cam = f["heads"], f["tails"], f["cam"]
    names = [str(x) for x in f["names"]]
    parent = {"spine_01": "pelvis"}
    tiles = []
    for t in range(0, len(masks), every):
        img = np.zeros(masks.shape[1:] + (3,), dtype=np.uint8)
        img[..., 0] = (masks[t] * 255).astype(np.uint8)
        img[..., 1] = (sil[t] * 255).astype(np.uint8)
        im = Image.fromarray(img)
        d = ImageDraw.Draw(im)
        for i, n in enumerate(names):
            hu, hv = project(heads[t, i], cam)
            tu, tv = project(tails[t, i], cam)
            col = (255, 255, 255) if n.endswith("_l") or "_" not in n or n.startswith("spine") else (80, 160, 255)
            d.line([(hu, hv), (tu, tv)], fill=col, width=2)
        d.text((4, 4), str(t), fill=(255, 255, 255))
        tiles.append(np.asarray(im))
    Image.fromarray(np.concatenate(tiles, 1)).save(out)


def side(fit, out, every):
    f = np.load(fit)
    heads, tails = f["heads"], f["tails"]
    names = [str(x) for x in f["names"]]
    H, W, s = 300, 200, 140
    tiles = []
    for t in range(0, len(heads), every):
        im = Image.new("RGB", (W, H * 2 // 1), (20, 20, 20))
        d = ImageDraw.Draw(im)
        cx = heads[t, names.index("pelvis")]
        for i, n in enumerate(names):
            col = (255, 255, 255) if n.endswith("_l") else ((80, 160, 255) if n.endswith("_r") else (200, 200, 0))
            # Front view: screen x = world X (the character's left on screen right), up = Z.
            a = (W / 2 + s * (heads[t, i, 0] - cx[0]), H * 0.55 - s * (heads[t, i, 2] - cx[2]))
            b = (W / 2 + s * (tails[t, i, 0] - cx[0]), H * 0.55 - s * (tails[t, i, 2] - cx[2]))
            d.line([a, b], fill=col, width=2)
            # Top view: screen x = world X, screen y = world Y (forward is up the screen).
            a = (W / 2 + s * (heads[t, i, 0] - cx[0]), H + H / 2 + s * (heads[t, i, 1] - cx[1]))
            b = (W / 2 + s * (tails[t, i, 0] - cx[0]), H + H / 2 + s * (tails[t, i, 1] - cx[1]))
            d.line([a, b], fill=col, width=2)
        d.text((4, 4), f"{t} front", fill=(255, 255, 255))
        d.text((4, H + 4), "top", fill=(255, 255, 255))
        tiles.append(np.asarray(im))
    Image.fromarray(np.concatenate(tiles, 1)).save(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["overlay", "side"])
    ap.add_argument("args", nargs="+")
    ap.add_argument("--every", type=int, default=6)
    a = ap.parse_args()
    if a.cmd == "overlay":
        overlay(*a.args, every=a.every)
    else:
        side(*a.args, every=a.every)


if __name__ == "__main__":
    main()
