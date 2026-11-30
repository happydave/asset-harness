"""WI 2789 spike: falsifiable check 1. Our body playing a known, keyed walk, rendered in the suit's colours on the
key green through the side camera, so the whole pipeline (masks, TAPIR, fit) can be run on it and its result compared
with the truth.

  synth.py render CALIB.json OUTDIR [--frames 49] [--width 480 --height 832]
  synth.py compare TRUTH.npz FIT.npz
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import torch
from PIL import Image

import body

COLOURS = {"torso": (255, 130, 20), "head": (15, 15, 15), "upperarm": (215, 25, 25), "forearm": (240, 215, 35),
           "hand": (120, 45, 170), "thigh": (30, 70, 190), "shin": (0, 190, 215), "foot": (245, 245, 245)}
GREEN = (90, 170, 100)


def keyed_walk(frames, cycles=2):
    """In-place walk keyed as sinusoids, the 882/885 way: hips swing the thighs, knees flex in swing, arms counter."""
    pose = body.Pose(frames)
    ph = torch.arange(frames, dtype=torch.float32) / (frames - 1) * 2 * math.pi * cycles
    with torch.no_grad():
        for side, sgn in (("l", 1.0), ("r", -1.0)):
            p = ph if side == "l" else ph + math.pi
            pose.rot[:, body.INDEX[f"thigh_{side}"], 0] = -0.45 * torch.sin(p)
            # Knee flexion peaks in swing (thigh moving forward).
            k = list(body.HINGES).index(f"calf_{side}")
            pose.flex[:, k] = 0.15 + 0.55 * torch.clamp(torch.sin(p + 0.9), min=0) ** 1.5
            pose.rot[:, body.INDEX[f"upperarm_{side}"], 0] = 0.35 * torch.sin(p)
            ka = list(body.HINGES).index(f"lowerarm_{side}")
            pose.flex[:, ka] = 0.25 + 0.15 * torch.sin(p)
        pose.trans[:, 2] = -0.02 * (1 - torch.cos(2 * ph)) / 2
    return pose


def render(calib_json, outdir, frames, width, height, device="cpu"):
    from pytorch3d.renderer.mesh.rasterize_meshes import rasterize_meshes
    from pytorch3d.structures import Meshes
    calib = json.loads(open(calib_json).read())
    rig = body.load_rig(device=device)
    chain = {k: torch.tensor(v, device=device) for k, v in calib["chain"].items()}
    side = calib["views"]["side"]
    # The side camera from the calibration masks (384x672), at the clip size.
    s = math.exp(side["cam"][0]) * height / 672.0
    cam = (s, side["cam"][1] * width / 384.0, side["cam"][2] * height / 672.0)
    pose = keyed_walk(frames).to(device)
    with torch.no_grad():
        # Facing as the side view does (its yaw only), arms brought down from the rest A-pose.
        pose.rot[:, body.INDEX["pelvis"], 2] += side["rot"][body.INDEX["pelvis"]][2]
        pose.rot[:, body.INDEX["upperarm_l"], 1] += 0.6
        pose.rot[:, body.INDEX["upperarm_r"], 1] -= 0.6
        heads, tails = body.scaled_rest(rig, chain)
        W, P, Tp = body.forward_kinematics(rig, pose.rotations(), pose.trans + torch.tensor(side["trans"], device=device), heads, tails)
        verts = body.body_vertices(W, P, Tp, rig["radii"] * chain["radius"])
    out = Path(outdir)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    n, V = verts.shape[1], verts.shape[2]
    F = body.CAPSULE_F.to(device)
    faces = torch.cat([F + k * V for k in range(n)], 0)
    group_colour = torch.tensor([COLOURS[body.GROUP_OF[b]] for b in body.NAMES], dtype=torch.float32, device=device)
    for t in range(frames):
        u, v, depth = body.to_screen(verts[t], cam)
        short = min(width, height)
        ndc = torch.stack([(width - 2 * u) / short, (height - 2 * v) / short, depth], -1).reshape(-1, 3)
        p2f, _, bary, _ = rasterize_meshes(Meshes(verts=[ndc], faces=[faces]), image_size=(height, width),
                                           blur_radius=0.0, faces_per_pixel=1, perspective_correct=False, bin_size=0)
        f = p2f[0, ..., 0]
        img = torch.tensor(GREEN, dtype=torch.float32, device=device).expand(height, width, 3).clone()
        hit = f >= 0
        bone = f[hit] // F.shape[0]
        # Lambert shading from the face normal in world space, light from the camera and above.
        w = verts[t].reshape(-1, 3)
        tri = faces[f[hit]]
        nrm = torch.cross(w[tri[:, 1]] - w[tri[:, 0]], w[tri[:, 2]] - w[tri[:, 0]], dim=-1)
        nrm = nrm / (nrm.norm(dim=-1, keepdim=True) + 1e-9)
        light = torch.tensor([0.8, -0.2, 0.55], device=device)
        light = light / light.norm()
        shade = 0.55 + 0.45 * (nrm @ light).abs()
        img[hit] = group_colour[bone] * shade[:, None]
        Image.fromarray(img.clamp(0, 255).byte().cpu().numpy()).save(out / "frames" / f"f_{t:04d}.png")
    np.savez_compressed(out / "truth.npz", heads=P.cpu().numpy(), tails=Tp.cpu().numpy(), names=np.array(body.NAMES))
    print(f"{frames} frames rendered to {out / 'frames'}")


def compare(truth, fit):
    a, b = np.load(truth), np.load(fit)
    ja = np.concatenate([a["heads"], a["tails"]], 1)
    jb = np.concatenate([b["heads"], b["tails"]], 1)
    names = list(a["names"])
    leg = float(np.linalg.norm(a["heads"][0, names.index("thigh_l")] - a["heads"][0, names.index("foot_l")]))
    err = np.linalg.norm(ja - jb, axis=-1)
    depth = np.abs(ja[..., 0] - jb[..., 0])
    res = {"mean_joint_err_m": round(float(err.mean()), 4), "mean_joint_err_leg": round(float(err.mean() / leg), 4),
           "p95_joint_err_m": round(float(np.percentile(err, 95)), 4),
           "mean_depth_err_m": round(float(depth.mean()), 4),
           "worst_joint": names[int(err.mean(0)[:len(names)].argmax())]}
    for j in ("hand_l", "hand_r", "foot_l", "foot_r"):
        i = names.index(j)
        res[f"err_{j}_m"] = round(float(err[:, i].mean()), 4)
    print(json.dumps(res, indent=1))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["render", "compare"])
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--frames", type=int, default=49)
    ap.add_argument("--width", type=int, default=480)
    ap.add_argument("--height", type=int, default=832)
    ap.add_argument("--device", default="cpu")
    x = ap.parse_args()
    if x.cmd == "render":
        render(x.a, x.b, x.frames, x.width, x.height, x.device)
    else:
        compare(x.a, x.b)


if __name__ == "__main__":
    main()
