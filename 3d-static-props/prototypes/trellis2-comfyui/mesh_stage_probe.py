#!/usr/bin/env python3
"""Which geometry stage makes a TRELLIS.2 mesh rough (WI 3278). Runs inside the ComfyUI container, with no server.

    mesh_stage_probe.py matmul                                  small batched products, GPU against CPU
    mesh_stage_probe.py bounds                                  where a batched product goes wrong, by batch and size
    mesh_stage_probe.py decode LATENT.pt OUT RUNS [--FLAG ...]  raw meshes OUT_1.pt ...; flags go to ComfyUI
    mesh_stage_probe.py post RAW.pt OUT REMESH DECIMATE RUNS [EINSUM] [--FLAG ...]
                                                                remesh and decimate as the geometry tail does
    mesh_stage_probe.py folds MESH.pt ...                       mesh_folds.py's figures for saved meshes
    mesh_stage_probe.py compare A.pt B.pt                       nearest-vertex distances, both ways

REMESH is cuda, cpu, or a saved remesh to start from; DECIMATE is cuda or cpu. EINSUM is native (default), check
(native, each result compared with an elementwise sum), elementwise (the sum used instead), host (that one product on
the CPU, the rest where DECIMATE says) or guarded (native, with the checkout's custom nodes loaded and rocm_bmm_guard
active, as in the server). The others run without the guard. With no GPU in the container, decode and post need --cpu.
Meshes are saved as {"v": float32, "f": int} on the CPU.
"""
import hashlib
import os
import sys
import time

sys.path.insert(0, "/opt/comfyui")
COMMAND, ARGS = sys.argv[1], [a for a in sys.argv[2:] if not a.startswith("--")]
sys.argv = [sys.argv[0]] + [a for a in sys.argv[2:] if a.startswith("--")]

import numpy as np  # noqa: E402
import torch  # noqa: E402

import mesh_folds  # noqa: E402

RESOLUTION, FACES = 768, 700_000  # the geometry tail's RemeshMesh and DecimateMesh settings


def say(*parts, sep=" "):
    print(*parts, sep=sep, flush=True)


def digest(tensor):
    return hashlib.sha256(tensor.contiguous().cpu().numpy().tobytes()).hexdigest()[:12]


def save(path, v, f):
    torch.save({"v": v.float().cpu(), "f": f.cpu()}, path)
    say(f"saved {path} vertices {v.shape[0]} faces {f.shape[0]} v {digest(v.float())} f {digest(f.long())}")


def load(path):
    mesh = torch.load(path, map_location="cpu", weights_only=True)
    return mesh["v"], mesh["f"]


def report(name, v, f):
    n, share, against, opened, crowded = mesh_folds.folds(v.double().cpu().numpy(), f.long().cpu().numpy())
    say("FOLDS", name, n, *(f"{s:.3f}" for s in share.values()), against, opened, crowded, sep="\t")


def edge_cost(v, q):
    """v·Q·v for each row, with no matrix product."""
    return ((v.unsqueeze(2) * q).sum(1) * v).sum(1)


def matmul():
    say("shape", "batch", "rows wrong", "worst relative error", "second run differs", sep="\t")
    gen = torch.Generator().manual_seed(3278)
    for batch in (2**16, 2**20 - 1, 2**20, 2**20 + 1, 2**21, 5_000_000, 12_000_000):
        v = torch.randn(batch, 4, generator=gen)
        half = torch.randn(batch, 4, 4, generator=gen)
        q = half * half.transpose(1, 2)
        cases = {
            "einsum ei,eij,ej->e": (lambda v, q: torch.einsum("ei,eij,ej->e", v, q, v), edge_cost),
            "bmm 1x4 4x4": (lambda v, q: torch.bmm(v.unsqueeze(1), q).squeeze(1),
                            lambda v, q: (v.unsqueeze(2) * q).sum(1)),
            "bmm 1x4 4x1": (lambda v, q: torch.bmm(v.unsqueeze(1), v.unsqueeze(2)).flatten(),
                            lambda v, q: (v * v).sum(1)),
            "einsum fi,fj->fij": (lambda v, q: torch.einsum("fi,fj->fij", v, v).flatten(1),
                                  lambda v, q: (v.unsqueeze(2) * v.unsqueeze(1)).flatten(1)),
            "elementwise ei,eij,ej->e": (edge_cost, edge_cost),
        }
        gv, gq = v.cuda(), q.cuda()
        for name, (product, reference) in cases.items():
            want = reference(v.double(), q.double()).float().reshape(batch, -1)
            scale = want.abs().amax(1).clamp_min(1)
            first, second = (product(gv, gq).cpu().reshape(batch, -1) for _ in range(2))
            off = (first - want).abs().amax(1) / scale
            wrong = ~(off < 1e-4)
            say(name, batch, int(wrong.sum()), f"{off.nan_to_num(float('inf')).max():.2e}",
                int((first != second).any(1).sum()), sep="\t")


def bounds():
    say("rows x inner x columns", "batch", "wrong", "first wrong", "last right", "wrong that are zero", sep="\t")
    gen = torch.Generator().manual_seed(3278)
    for m, k, n in ((1, 4, 1), (1, 4, 4), (3, 3, 3), (4, 4, 4), (1, 16, 16), (1, 32, 32), (1, 64, 64), (64, 64, 64)):
        for batch in (65535, 65536, 65537, 131072, 200_000):
            if batch * max(m * k, k * n, m * n) > 1 << 29:
                continue
            a, b = torch.randn(batch, m, k, generator=gen), torch.randn(batch, k, n, generator=gen)
            want = torch.bmm(a, b).flatten(1)
            got = torch.bmm(a.cuda(), b.cuda()).cpu().flatten(1)
            wrong = ~((got - want).abs().amax(1) < 1e-3)
            rows, right = wrong.nonzero().flatten(), (~wrong).nonzero().flatten()
            say(f"{m} x {k} x {n}", batch, len(rows), int(rows[0]) if len(rows) else "-",
                int(right[-1]) if len(right) else "-", int((got[wrong] == 0).all(1).sum()), sep="\t")
    say("double precision", "batch", "wrong", "first wrong", sep="\t")
    for batch in (65536, 65537, 1_048_577):
        a, b = (torch.randn(batch, 3, 3, generator=gen, dtype=torch.float64) for _ in range(2))
        wrong = ~((torch.bmm(a.cuda(), b.cuda()).cpu() - torch.bmm(a, b)).abs().amax((1, 2)) < 1e-6)
        say("3 x 3 x 3", batch, int(wrong.sum()), int(wrong.nonzero()[0]) if wrong.any() else "-", sep="\t")
    say("result buffer filled first", "fill", "batch", "wrong", "wrong rows still holding the fill", sep="\t")
    for batch in (65537, 200_000, 1_048_577, 5_000_000):
        a, b = torch.randn(batch, 1, 4, generator=gen), torch.randn(batch, 4, 4, generator=gen)
        want = torch.bmm(a, b)
        for fill in (7.0, -3.0):
            out = torch.full((batch, 1, 4), fill, device="cuda")
            place = out.data_ptr()
            torch.bmm(a.cuda(), b.cuda(), out=out)
            assert out.data_ptr() == place, "bmm moved the result buffer"
            got = out.cpu()
            wrong = ~((got - want).abs().amax((1, 2)) < 1e-3)
            say("1 x 4 x 4", fill, batch, int(wrong.sum()), int((got[wrong] == fill).all((1, 2)).sum())
                if wrong.any() else 0, sep="\t")


def decode():
    import asyncio
    import comfy.options
    comfy.options.enable_args_parsing()
    import folder_paths  # noqa: F401
    import nodes
    import comfy.ldm.trellis2.vae as vae_mod
    from comfy_extras import nodes_trellis2
    latent, out, runs = ARGS[0], ARGS[1], int(ARGS[2])
    asyncio.run(nodes.init_extra_nodes(init_custom_nodes=True, init_api_nodes=False))
    say("rocm_gemm_guard installed:", hasattr(vae_mod.SparseLinear, "rocm_gemm_guard_original"))
    vae = nodes.VAELoader().load_vae("trellis_2_shape_vae_bf16.safetensors")[0]
    samples = torch.load(latent, map_location="cpu", weights_only=False)
    for run in range(1, runs + 1):
        with torch.inference_mode():
            result = nodes_trellis2.VaeDecodeShapeTrellis.execute(samples, vae)
        mesh = result.args[0]
        v, f = mesh.vertices.reshape(-1, 3), mesh.faces.reshape(-1, 3)
        say("non-finite vertices", int((~torch.isfinite(v)).any(1).sum()))
        save(f"{out}_{run}.pt", v, f)


class Einsum:
    """Stands in for the torch module inside qem_decimate, changing einsum only."""

    def __init__(self, mode):
        self.mode, self.calls = mode, []

    def __getattr__(self, name):
        return getattr(torch, name)

    def einsum(self, form, *operands):
        if form != "ei,eij,ej->e":
            return torch.einsum(form, *operands)
        v, q, _ = operands
        want = edge_cost(v, q)
        if self.mode == "elementwise":
            return want
        if self.mode == "host":
            return torch.einsum(form, *(x.cpu() for x in operands)).to(v.device)
        got = torch.einsum(form, *operands)
        off = (got - want).abs() / want.abs().clamp_min(1e-12)
        self.calls.append((v.shape[0], int((~(off < 0.1)).sum()), float((got - want).abs().max())))
        return got


def load_guard():
    """Load the custom nodes as the server does, and stop unless rocm_bmm_guard says it is active."""
    import asyncio
    import logging
    import folder_paths  # noqa: F401
    import nodes
    lines, handler = [], logging.Handler(logging.INFO)
    handler.emit = lambda record: lines.append(record.getMessage())
    log = logging.getLogger("rocm_bmm_guard")
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    asyncio.run(nodes.init_extra_nodes(init_custom_nodes=True, init_api_nodes=False))
    for line in lines:
        say("guard log:", line)
    if not any(line.startswith("rocm_bmm_guard: active") for line in lines):
        sys.exit("rocm_bmm_guard is not active; is it in custom_nodes?")


def post():
    import comfy.options
    comfy.options.enable_args_parsing()
    from comfy_extras.mesh3d.postprocess import qem_decimate, remesh
    raw, out, remesh_on, decimate_on, runs = ARGS[0], ARGS[1], ARGS[2], ARGS[3], int(ARGS[4])
    mode = ARGS[5] if len(ARGS) > 5 else "native"
    assert mode in ("native", "check", "elementwise", "host", "guarded"), mode
    if mode == "guarded":
        load_guard()
        for module in (qem_decimate, remesh):
            if not getattr(module.torch, "rocm_bmm_guard", None):
                sys.exit(f"{module.__name__} is not guarded")
    v, f = load(raw)
    say(f"raw {raw} vertices {v.shape[0]} faces {f.shape[0]} remesh {remesh_on} decimate {decimate_on} einsum {mode}")
    for run in range(1, runs + 1):
        started = time.time()
        with torch.inference_mode():
            if os.path.exists(remesh_on):
                rv, rf = load(remesh_on)
            else:
                rv, rf = remesh.remesh_narrow_band_dc(
                    v.to(remesh_on), f.to(remesh_on, torch.int64), resolution=RESOLUTION, band=1.0, project_back=0.0,
                    qef=False, sign_mode="udf", manifold=False, fix_poles=False, smooth_iters=20,
                    drop_small_components=0.01, drop_inverted_components=False, drop_enclosed_components=False,
                    scale=(RESOLUTION + 3.0) / RESOLUTION, center=torch.zeros(3, device=remesh_on), colors=None)[:2]
                save(f"{out}_{run}_remesh.pt", rv, rf)
                say(f"run {run}: remesh {time.time() - started:.1f} s")
                report(f"{os.path.basename(out)}_{run}_remesh", rv, rf)
            started = time.time()
            stand_in = Einsum(mode)
            if mode != "guarded":
                qem_decimate.torch = torch if mode == "native" else stand_in
            dv, df = qem_decimate.qem_decimate_simplify(rv.to(decimate_on), rf.to(decimate_on), FACES,
                                                        colors=None, config=qem_decimate.QEMConfig())[:2]
        save(f"{out}_{run}.pt", dv, df)
        say(f"run {run}: decimate {time.time() - started:.1f} s")
        for edges, wrong, worst in stand_in.calls:
            say(f"einsum: {edges} edges, {wrong} off by more than 10 %, worst difference {worst:.3e}")
        report(f"{os.path.basename(out)}_{run}", dv, df)
        del rv, rf, dv, df
        torch.cuda.empty_cache()


def compare():
    from scipy.spatial import cKDTree
    (a, fa), (b, fb) = load(ARGS[0]), load(ARGS[1])
    say(f"vertices {len(a)} {len(b)} faces {len(fa)} {len(fb)}")
    if len(a) == len(b):
        away = (a - b).norm(dim=1)
        say(f"in order: equal {int((a == b).all(1).sum())}, median {away.median():.3e}, max {away.max():.3e}",
            f"faces equal {len(fa) == len(fb) and bool((fa == fb).all())}")
    for name, x, y in (("A to B", a, b), ("B to A", b, a)):
        d = cKDTree(y.numpy()).query(x.numpy(), workers=-1)[0]
        p = np.percentile(d, (50, 99, 99.9, 100))
        say(name, *(f"{q} {value:.3e}" for q, value in zip(("p50", "p99", "p99.9", "max"), p)),
            "beyond a voxel", int((d > 1 / 1024).sum()))


if __name__ == "__main__":
    say("torch", torch.__version__, "device", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none")
    if COMMAND in ("post", "folds"):
        say("FOLDS", "mesh", "triangles", ">30 %", ">60 %", ">120 %", "wound against", "open", "crowded", sep="\t")
    if COMMAND == "folds":
        for path in ARGS:
            report(os.path.basename(path), *load(path))
    else:
        {"matmul": matmul, "bounds": bounds, "decode": decode, "post": post, "compare": compare}[COMMAND]()
