"""WI 2789 spike: fit our rig to a clip by analysis-by-synthesis.

  fit.py calibrate SIDE.npz FRONT.npz OUT.json
  fit.py clip CLIP.npz CALIB.json OUT.npz [--iters 400] [--init side|mirror] [--device cpu]

Targets are the part masks (prep.py masks) and, for clips, TAPIR tracks (prep.py tracks). The rig is body.py's
capsule body on MPFB's game_engine skeleton; the camera is orthographic and locked for the clip.
"""
import argparse
import json
import math

import numpy as np
import torch

import body

torch.set_num_threads(8)


def mask_loss(sil, target):
    """Soft IoU loss per frame and group, averaged; target and sil are [T, G, H, W]."""
    inter = (sil * target).sum((-1, -2))
    union = (sil + target - sil * target).sum((-1, -2)) + 1e-6
    present = (target.sum((-1, -2)) + sil.sum((-1, -2))) > 1.0
    iou = inter / union
    return (1 - iou)[present].mean(), iou


def overlay(sil, target, path):
    """Rendered against target foreground: target only red, render only green, both yellow; per part in a row."""
    from PIL import Image
    a = sil.detach().clamp(0, 1).cpu().numpy()
    b = target.detach().clamp(0, 1).cpu().numpy()
    G, H, W = a.shape
    tiles = []
    for g in [None] + list(range(G)):
        x = a.max(0) if g is None else a[g]
        y = b.sum(0).clip(0, 1) if g is None else b[g]
        img = np.zeros((H, W, 3), dtype=np.uint8)
        img[..., 0] = (y * 255).astype(np.uint8)
        img[..., 1] = (x * 255).astype(np.uint8)
        tiles.append(img)
    Image.fromarray(np.concatenate(tiles, 1)).save(path)


class Geometry:
    """Long-range part terms that need no rasteriser, in pixels at the mask size:
    coverage pulls each target pixel of a part to the nearest capsule of that part (one-sided chamfer), and
    inside pushes points along each bone's axis into the target through its distance transform."""

    def __init__(self, masks, device, samples=160, seed=0):
        import cv2
        T, G, H, W = masks.shape
        rng = np.random.default_rng(seed)
        pts = np.zeros((T, G, samples, 2), dtype=np.float32)
        wts = np.zeros((T, G, samples), dtype=np.float32)
        dts = np.zeros((T, G, H, W), dtype=np.float32)
        for t in range(T):
            for g in range(G):
                m = masks[t, g] > 0.5
                ys, xs = np.nonzero(m)
                if len(ys):
                    k = rng.choice(len(ys), size=samples, replace=len(ys) < samples)
                    pts[t, g, :, 0], pts[t, g, :, 1] = xs[k] + 0.5, ys[k] + 0.5
                    wts[t, g] = 1.0
                    dts[t, g] = cv2.distanceTransform((~m).astype(np.uint8), cv2.DIST_L2, 5)
                else:
                    dts[t, g] = 50.0
        self.pts = torch.tensor(pts, device=device)
        self.wts = torch.tensor(wts, device=device)
        self.dts = torch.tensor(dts, device=device)
        self.H, self.W = H, W
        self.groups = [[body.INDEX[b] for b in body.GROUPS[g]] for g in body.GROUP_NAMES]

    def loss(self, P, Tp, radii, cam):
        s = cam[0]
        u0, v0, _ = body.to_screen(P, cam)
        u1, v1, _ = body.to_screen(Tp, cam)
        a = torch.stack([u0, v0], -1)          # [T, n, 2]
        b = torch.stack([u1, v1], -1)
        cover, inside = 0.0, 0.0
        lin = torch.linspace(0, 1, 6, device=a.device)
        for g, bones in enumerate(self.groups):
            A, B = a[:, bones], b[:, bones]                                  # [T, k, 2]
            p = self.pts[:, g][:, :, None, :]                                # [T, S, 1, 2]
            ab = (B - A)[:, None]
            tt = (((p - A[:, None]) * ab).sum(-1) / ((ab * ab).sum(-1) + 1e-6)).clamp(0, 1)
            d = torch.sqrt(((A[:, None] + tt[..., None] * ab - p) ** 2).sum(-1) + 1e-6)   # [T, S, k]
            d = torch.relu(d - radii[bones] * s).min(-1).values
            cover = cover + (d * self.wts[:, g]).sum() / (self.wts[:, g].sum() + 1e-6)
            q = A[:, :, None, :] + lin[None, None, :, None] * (B - A)[:, :, None, :]   # [T, k, 6, 2]
            grid = torch.stack([q[..., 0] / self.W * 2 - 1, q[..., 1] / self.H * 2 - 1], -1).reshape(len(q), 1, -1, 2)
            dt = torch.nn.functional.grid_sample(self.dts[:, g:g + 1], grid, align_corners=False, padding_mode="border")
            present = (self.wts[:, g].sum(-1) > 0).float()[:, None]
            inside = inside + (dt[:, 0, 0] * present).mean()
        return (cover + inside) / len(self.groups) / (0.05 * s)


def sigma_at(it, iters, start=3e-3, end=1e-4):
    """Coarse to fine: the edge softness falls geometrically over the first two thirds of the run."""
    f = min(1.0, it / (0.66 * iters))
    return start * (end / start) ** f


def make_cam(params):
    return (torch.exp(params[0]), params[1], params[2])


def render_pose(rig, pose, chain, cam, renderer, gmask, trans_offset=None):
    heads, tails = body.scaled_rest(rig, chain)
    R = pose.rotations()
    trans = pose.trans if trans_offset is None else pose.trans + trans_offset
    W, P, Tp = body.forward_kinematics(rig, R, trans, heads, tails)
    verts = body.body_vertices(W, P, Tp, rig["radii"] * chain["radius"])
    sil = renderer.silhouettes(verts, cam, gmask)
    return sil, W, P, Tp, verts, heads, tails


def calibrate(side_npz, front_npz, out, iters=800, device="cpu"):
    """Shared chain scales from a side and a front A-pose view, each with its own camera and pose."""
    rig = body.load_rig(device=device)
    gmask = body.group_mask(device)
    chain = {c: torch.nn.Parameter(torch.tensor(1.0, device=device)) for c in list(body.CHAINS) + ["radius"]}
    views = {}
    height = float(rig["heads"][body.INDEX["head"], 2] - rig["ground"]) + 0.2
    for name, path in (("side", side_npz), ("front", front_npz)):
        m = torch.tensor(np.load(path)["masks"][:1], device=device)
        H, W = m.shape[-2:]
        fg = m.sum(1)[0] > 0.5
        ys, xs = np.nonzero(fg.cpu().numpy())
        s0 = (ys.max() - ys.min()) / height
        pose = body.Pose(1).to(device)
        yaw = 0.0 if name == "side" else math.pi / 2        # the front view faces the camera (+X)
        with torch.no_grad():
            pose.rot[0, body.INDEX["pelvis"]] = torch.tensor([0.0, 0.0, yaw], device=device)
        u0 = float(xs.mean()) - s0 * float(rig["heads"][body.INDEX["pelvis"], 1])
        v0 = float(ys.max()) + s0 * rig["ground"]
        camp = torch.nn.Parameter(torch.tensor([math.log(s0), u0, v0], device=device))
        views[name] = (m, pose, camp, body.Renderer(H, W, device=device))
    params = list(chain.values())
    for _, pose, camp, _ in views.values():
        params += list(pose.parameters()) + [camp]
    opt = torch.optim.Adam(params, lr=0.01)
    for it in range(iters):
        for _, _, _, ren in views.values():
            ren.set_sigma(sigma_at(it, iters))
        opt.zero_grad()
        total = 0.0
        for name, (m, pose, camp, ren) in views.items():
            sil = render_pose(rig, pose, chain, make_cam(camp), ren, gmask)[0]
            l, iou = mask_loss(sil, m)
            total = total + l
        reg = sum((p - 1.0) ** 2 for p in chain.values()) * 0.1
        reg = reg + sum(10.0 * body.flex_penalty(v[1]) for v in views.values())
        (total + reg).backward()
        opt.step()
        if it % 50 == 0 or it == iters - 1:
            print(f"calib {it}: loss {float(total):.4f} " + " ".join(f"{k}={float(v):.3f}" for k, v in chain.items()))
    res = {"chain": {k: float(v) for k, v in chain.items()},
           "views": {n: {"cam": [float(x) for x in v[2]], "rot": v[1].rot.detach()[0].tolist(),
                         "flex": v[1].flex.detach()[0].tolist(), "trans": v[1].trans.detach()[0].tolist()}
                     for n, v in views.items()}}
    with torch.no_grad():
        for name, (m, pose, camp, ren) in views.items():
            ren.set_sigma(1e-4)
            sil = render_pose(rig, pose, chain, make_cam(camp), ren, gmask)[0]
            res["views"][name]["iou"] = mask_loss(sil, m)[1][0].tolist()
            overlay(sil[0], m[0], out.replace(".json", f"_{name}.png"))
    open(out, "w").write(json.dumps(res, indent=1))
    print("groups", body.GROUP_NAMES)
    for n in res["views"]:
        print(n, "iou", [round(x, 3) for x in res["views"][n]["iou"]])


def anchors_from_frame0(rig, P, W, verts, cam, renderer, queries):
    """Each frame-0 query pixel to the bone whose surface is visible there, as a bone-local 3D point."""
    from pytorch3d.renderer.mesh.rasterize_meshes import rasterize_meshes
    from pytorch3d.structures import Meshes
    n, V = verts.shape[1], verts.shape[2]
    u, v, depth = body.to_screen(verts[0], cam)
    short = min(renderer.H, renderer.W)
    ndc = torch.stack([(renderer.W - 2 * u) / short, (renderer.H - 2 * v) / short, depth], -1).reshape(-1, 3)
    F = body.CAPSULE_F.to(ndc.device)
    faces = torch.cat([F + k * V for k in range(n)], 0)
    p2f, _, bary, _ = rasterize_meshes(Meshes(verts=[ndc], faces=[faces]), image_size=(renderer.H, renderer.W),
                                       blur_radius=0.0, faces_per_pixel=1, perspective_correct=False, bin_size=0)
    world = verts[0].reshape(-1, 3)
    bones, local, ok = [], [], []
    for qx, qy in queries:
        x, y = min(int(qx), renderer.W - 1), min(int(qy), renderer.H - 1)
        f = int(p2f[0, y, x, 0])
        if f < 0:
            bones.append(0); local.append([0.0, 0.0, 0.0]); ok.append(False)
            continue
        b = f // F.shape[0]
        tri = faces[f]
        X = (bary[0, y, x, 0][:, None] * world[tri]).sum(0)
        L = W[0, b].T @ (X - P[0, b])
        bones.append(int(b)); local.append(L.tolist()); ok.append(True)
    return torch.tensor(bones), torch.tensor(local), torch.tensor(ok)


def fit_clip(clip_npz, calib_json, out, iters, init, device, w_track=1.0, geo_start=2.0):
    d = np.load(clip_npz)
    masks = torch.tensor(d["masks"], device=device)
    T, G, H, Wd = masks.shape
    calib = json.loads(open(calib_json).read())
    rig = body.load_rig(device=device)
    chain = {k: torch.tensor(v, device=device) for k, v in calib["chain"].items()}
    gmask = body.group_mask(device)
    ren = body.Renderer(H, Wd, device=device)
    side = calib["views"]["side"]

    # Frame 0 is the pinned side still: fit its camera and pose first, from the calibrated side pose.
    pose0 = body.Pose(1).to(device)
    with torch.no_grad():
        pose0.rot[0] = torch.tensor(side["rot"], device=device)
        pose0.flex[0] = torch.tensor(side["flex"], device=device)
        pose0.trans[0] = torch.tensor(side["trans"], device=device)
        if init == "mirror":
            # The same silhouette with the far and near limbs swapped: a depth-ambiguity probe.
            for a, b in (("thigh_l", "thigh_r"), ("calf_l", "calf_r"), ("upperarm_l", "upperarm_r"),
                         ("lowerarm_l", "lowerarm_r")):
                ia, ib = body.INDEX[a], body.INDEX[b]
                ra, rb = pose0.rot[0, ia].clone(), pose0.rot[0, ib].clone()
                pose0.rot[0, ia], pose0.rot[0, ib] = rb, ra
    m0 = masks[:1]
    camp = torch.nn.Parameter(torch.tensor([side["cam"][0] + math.log(H / 672.0), side["cam"][1] * Wd / 384.0,
                                            side["cam"][2] * H / 672.0], device=device))
    opt = torch.optim.Adam(list(pose0.parameters()) + [camp], lr=0.01)
    for it in range(150):
        ren.set_sigma(sigma_at(it, 150))
        opt.zero_grad()
        sil = render_pose(rig, pose0, chain, make_cam(camp), ren, gmask)[0]
        l, iou0 = mask_loss(sil, m0)
        l = l + 10.0 * body.flex_penalty(pose0)
        l.backward()
        opt.step()
    cam = tuple(x.detach() for x in make_cam(camp))
    print(f"frame 0: loss {float(l):.4f}, scale {float(cam[0]):.1f} px/m")

    with torch.no_grad():
        sil, W0, P0, T0, v0, heads, tails = render_pose(rig, pose0, chain, cam, ren, gmask)
    have_tracks = "tracks" in d.files
    if have_tracks:
        trk = torch.tensor(d["tracks"], device=device)           # [N, T, 2]
        vis = torch.tensor(d["visible"], device=device).float()  # [N, T]
        abone, alocal, aok = anchors_from_frame0(rig, P0, W0, v0, cam, ren, d["queries"])
        abone, alocal, aok = abone.to(device), alocal.to(device), aok.to(device)
        vis = vis * aok[:, None].float()
        print(f"tracks: {int(aok.sum())} of {len(aok)} anchored")

    geo = Geometry(d["masks"], device)
    pw = body.prior_weights(device)
    pose = body.Pose(T).to(device)
    with torch.no_grad():
        pose.rot[:] = pose0.rot[0]
        pose.flex[:] = pose0.flex[0]
        pose.trans[:] = pose0.trans[0]
    opt = torch.optim.Adam(pose.parameters(), lr=0.02)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, iters, eta_min=0.002)
    s = float(cam[0])
    hist = []
    for it in range(iters):
        ren.set_sigma(sigma_at(it, iters))
        opt.zero_grad()
        sil, Wt, Pt, Tt, _, _, _ = render_pose(rig, pose, chain, cam, ren, gmask)
        l_mask, iou = mask_loss(sil, masks)
        l_geo = geo.loss(Pt, Tt, rig["radii"] * chain["radius"], cam)
        # Long-range coverage leads early and tapers, so parts are claimed before edges are refined.
        w_geo = geo_start * (0.1 ** min(1.0, it / (0.6 * iters)))
        loss = l_mask + w_geo * l_geo
        l_trk = torch.tensor(0.0, device=device)
        if have_tracks:
            X = Pt[:, abone] + (Wt[:, abone] @ alocal[None, :, :, None])[..., 0]   # [T, N, 3]
            u, v, _ = body.to_screen(X, cam)
            err = torch.stack([u, v], -1) - trk.permute(1, 0, 2)                   # [T, N, 2]
            dist = torch.sqrt((err ** 2).sum(-1) + 1.0)                              # pixels, robust
            l_trk = (dist * vis.T).sum() / (vis.sum() + 1e-6) / (0.05 * s)          # in units of 5 cm
            loss = loss + w_track * 0.5 * l_trk
        acc_t = ((pose.trans[2:] - 2 * pose.trans[1:-1] + pose.trans[:-2]) ** 2).sum(-1).mean()
        acc_r = ((pose.rot[2:] - 2 * pose.rot[1:-1] + pose.rot[:-2]) ** 2).sum(-1).mean()
        acc_f = ((pose.flex[2:] - 2 * pose.flex[1:-1] + pose.flex[:-2]) ** 2).mean()
        prior = (((pose.rot - pose0.rot.detach()) ** 2) * pw).sum(-1).mean()
        # Feet stay above the floor: the ground is z = rig ground (the rest pose stands on it).
        feet = torch.stack([Pt[:, body.INDEX["ball_l"], 2], Pt[:, body.INDEX["ball_r"], 2],
                            Tt[:, body.INDEX["ball_l"], 2], Tt[:, body.INDEX["ball_r"], 2]], -1)
        floor = torch.relu(rig["ground"] + 0.02 - feet).pow(2).mean()
        loss = loss + 5.0 * (acc_t * 100 + acc_r + acc_f) + 0.02 * prior + 100.0 * floor + 10.0 * body.flex_penalty(pose)
        loss.backward()
        opt.step()
        sched.step()
        if it % 50 == 0 or it == iters - 1:
            hist.append([it, float(loss), float(l_mask), float(l_trk)])
            print(f"it {it}: loss {float(loss):.4f} mask {float(l_mask):.4f} geo {float(l_geo):.3f} track {float(l_trk):.3f}")

    ren.set_sigma(1e-4)
    with torch.no_grad():
        sil, Wt, Pt, Tt, verts, heads, tails = render_pose(rig, pose, chain, cam, ren, gmask)
        _, iou = mask_loss(sil, masks)
        track_px = None
        if have_tracks:
            X = Pt[:, abone] + (Wt[:, abone] @ alocal[None, :, :, None])[..., 0]
            u, v, _ = body.to_screen(X, cam)
            err = torch.sqrt(((torch.stack([u, v], -1) - trk.permute(1, 0, 2)) ** 2).sum(-1))
            track_px = ((err * vis.T).sum(1) / (vis.T.sum(1) + 1e-6)).cpu().numpy()
        fg_iou = []
        for t in range(T):
            a = sil[t].clamp(0, 1).max(0).values
            b = masks[t].sum(0).clamp(0, 1)
            fg_iou.append(float((a * b).sum() / ((a + b - a * b).sum() + 1e-6)))
    np.savez_compressed(out, heads=Pt.cpu().numpy(), tails=Tt.cpu().numpy(), rot=Wt.cpu().numpy(), names=np.array(body.NAMES),
                        cam=np.array([float(c) for c in cam]), iou=iou.cpu().numpy(), fg_iou=np.array(fg_iou),
                        track_px=track_px if track_px is not None else np.zeros(0),
                        sil=(sil.max(1).values.cpu().numpy() * 255).astype(np.uint8),
                        rest_heads=heads.cpu().numpy(), rest_tails=tails.cpu().numpy(), ground=rig["ground"],
                        hist=np.array(hist), init=init)
    print(f"done: foreground IoU mean {np.mean(fg_iou):.3f} min {np.min(fg_iou):.3f}"
          + (f"; track error mean {np.mean(track_px):.2f} px" if track_px is not None else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["calibrate", "clip"])
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("c")
    ap.add_argument("--iters", type=int, default=400)
    ap.add_argument("--init", default="side", choices=["side", "mirror"])
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--w-track", type=float, default=1.0)
    ap.add_argument("--geo-start", type=float, default=2.0)
    x = ap.parse_args()
    if x.cmd == "calibrate":
        calibrate(x.a, x.b, x.c, device=x.device)
    else:
        fit_clip(x.a, x.b, x.c, x.iters, x.init, x.device, x.w_track, x.geo_start)


if __name__ == "__main__":
    main()
