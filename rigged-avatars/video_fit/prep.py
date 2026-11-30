"""WI 2789 spike: frames to part masks by the suit's colours, and TAPIR point tracks.

  prep.py masks FRAMES_DIR OUT.npz [--scale 0.5]
  prep.py tracks OUT.npz CKPT [--points 400] [--device cuda]
  prep.py labels OUT.npz PNG          (a label image of frame 0, to look at)

Labels (OpenCV HSV, hue 0-180): black (low value) is the head, white (low saturation, high value) the feet, and
hue bands give the rest; the green key is background. The thresholds were set on the performer stills.
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image

GROUPS = ["torso", "head", "upperarm", "forearm", "hand", "thigh", "shin", "foot"]
PALETTE = np.array([[255, 140, 0], [20, 20, 20], [220, 30, 30], [240, 220, 40], [130, 50, 180],
                    [30, 80, 200], [0, 200, 220], [255, 255, 255]], dtype=np.uint8)


def label_image(rgb):
    """Group index per pixel, -1 for background. rgb is uint8 [H, W, 3]."""
    import cv2
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.int32)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    lab = np.full(h.shape, -1, dtype=np.int32)
    chroma = s >= 70
    lab[chroma & ((h < 7) | (h >= 168))] = 2          # red upper arms
    lab[chroma & (h >= 7) & (h < 19)] = 0             # orange torso
    lab[chroma & (h >= 19) & (h < 36)] = 3            # yellow forearms
    lab[chroma & (h >= 84) & (h < 100)] = 6           # cyan shins
    lab[chroma & (h >= 100) & (h < 128)] = 5          # blue thighs
    lab[chroma & (h >= 128) & (h < 168)] = 4          # purple hands
    lab[(v < 70)] = 1                                 # black hood and neck
    lab[(s < 45) & (v > 175)] = 7                     # white shoes
    # Background green stays -1 (36 <= h < 84), as do weak-chroma greys of the backdrop.
    return lab


def masks(frames_dir, out, scale):
    files = sorted(Path(frames_dir).glob("*.png"))
    labs, rgbs = [], []
    for f in files:
        im = Image.open(f).convert("RGB")
        rgb = np.asarray(im)
        lab = label_image(rgb)
        labs.append(lab)
        small = im.resize((round(im.width * scale), round(im.height * scale)), Image.BILINEAR)
        rgbs.append(np.asarray(small))
    labs = np.stack(labs)
    T, H, W = labs.shape
    h, w = round(H * scale), round(W * scale)
    soft = np.zeros((T, len(GROUPS), h, w), dtype=np.float32)
    for g in range(len(GROUPS)):
        m = (labs == g).astype(np.float32)
        # Area-average to the working size.
        soft[:, g] = np.stack([np.asarray(Image.fromarray(x).resize((w, h), Image.BOX)) for x in m])
    np.savez_compressed(out, masks=soft, rgb=np.stack(rgbs), labels0=labs[0].astype(np.int8),
                        files=np.array([f.name for f in files]), scale=scale)
    fg = soft.sum(1)
    print(f"{T} frames {W}x{H} -> {w}x{h}; foreground share per frame mean {fg.mean():.3f}, "
          f"min {fg.mean((1, 2)).min():.3f}, max {fg.mean((1, 2)).max():.3f}")


def tracks(npz, ckpt, points, device):
    import torch
    from tapnet.torch import tapir_model
    d = dict(np.load(npz))
    rgb = d["rgb"]                       # [T, h, w, 3]
    T, h, w, _ = rgb.shape
    fg = d["masks"][0].sum(0) > 0.5      # frame-0 foreground at working size
    ys, xs = np.nonzero(fg)
    rng = np.random.default_rng(0)
    pick = rng.choice(len(ys), size=min(points, len(ys)), replace=False)
    qy, qx = ys[pick] + 0.5, xs[pick] + 0.5
    S = 256
    video = np.stack([np.asarray(Image.fromarray(f).resize((S, S), Image.BILINEAR)) for f in rgb])
    video = torch.tensor(video, dtype=torch.float32, device=device)[None] / 127.5 - 1.0
    q = np.stack([np.zeros_like(qy), qy * S / h, qx * S / w], -1)
    q = torch.tensor(q, dtype=torch.float32, device=device)[None]
    # tapir_checkpoint_panning.pt is the original TAPIR: no extra convolutions, pyramid level 0.
    model = tapir_model.TAPIR(pyramid_level=0, extra_convs=False)
    model.load_state_dict(torch.load(ckpt, map_location="cpu"))
    model = model.to(device).eval()
    with torch.no_grad():
        out = model(video, q)
    trk = out["tracks"][0].cpu().numpy()                  # [N, T, 2] x, y in 256 space
    occ = torch.sigmoid(out["occlusion"][0]).cpu().numpy()
    exp = torch.sigmoid(out["expected_dist"][0]).cpu().numpy()
    vis = (1 - occ) * (1 - exp) > 0.5
    trk[..., 0] *= w / S
    trk[..., 1] *= h / S
    d.update(tracks=trk.astype(np.float32), visible=vis, queries=np.stack([qx, qy], -1).astype(np.float32))
    np.savez_compressed(npz, **d)
    print(f"{len(pick)} tracks over {T} frames; visible share {vis.mean():.3f}")


def labels_png(npz, png):
    d = np.load(npz)
    lab = d["labels0"].astype(np.int32)
    img = np.zeros(lab.shape + (3,), dtype=np.uint8)
    img[...] = (0, 120, 0)
    for g in range(len(GROUPS)):
        img[lab == g] = PALETTE[g]
    Image.fromarray(img).save(png)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["masks", "tracks", "labels"])
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--scale", type=float, default=0.5)
    ap.add_argument("--points", type=int, default=400)
    ap.add_argument("--device", default="cpu")
    x = ap.parse_args()
    if x.cmd == "masks":
        masks(x.a, x.b, x.scale)
    elif x.cmd == "tracks":
        tracks(x.a, x.b, x.points, x.device)
    else:
        labels_png(x.a, x.b)


if __name__ == "__main__":
    main()
