#!/usr/bin/env python3
"""Products of many rows by few columns, as ComfyUI's own functions make them, on a GPU against the CPU (WI 3334).

    cd /opt/comfyui && python /opt/lane/repro_gemm_sites.py [--site-packages DIR] [--check] [--missing-ok] [--parts A,B]

The parts, all run by default: `control`, the known defect; `chunk`, the lengths rocm_gemm_guard makes; `wide`, TRELLIS.2's
wider layers, which it splits at 2^19 rows in fp32 and 2^21 in fp16 and bf16; `sites`, ComfyUI's own functions; `solver`;
`conv`, convolutions; `sweep`, lengths, widths and orders with a summary; and `long`, the wider layers past 2^21 rows, in
fp16 and bf16. A "row" is one step along the long side, whichever way round the product is. Each call is made twice. Before
each, the memory the allocator will hand out is filled with NaN, so a result that is never written cannot pass as an older
right one. A row is wrong when a value is not finite, or is off from the fp64 reference by more than the tolerance times the
reference's largest value. Inside a function that makes other tensors first, an unwritten row can hold one of those instead of the
fill, so it is off but finite. The same call on the CPU in the same precision must have no wrong row, or the run stops.

--site-packages DIR runs on the torch in DIR, as repro_batched.py does. --check stops after one small call of each kind
on the CPU and needs no GPU. Exit 1 when a ComfyUI site could not be imported, unless --missing-ok, for a ComfyUI that
does not have them all. Exit 0 otherwise: the table is the result.
"""
import os
import sys

import torch
import torch.nn.functional as F
from torch.utils._python_dispatch import TorchDispatchMode

import repro_batched as B

LIMIT = 1 << 20
ABOVE = 1_577_827
VERTICES = 13_205_794  # one crate's raw mesh
LENGTHS = (LIMIT // 4, LIMIT // 4 + 1, LIMIT // 2, LIMIT // 2 + 1, LIMIT, LIMIT + 1, ABOVE, 2 * LIMIT + 1, 4 * LIMIT + 1,
           VERTICES)
INNERS, WIDTHS = (3, 4, 64), (1, 3, 8, 16, 17, 32, 64)
MOST_ELEMENTS = 135_000_000
MOST_BYTES = 5 << 30  # one operand or result of a wide layer; it must fit in FILL_BYTES
NAN_BITS = 0x7FFF7FFF  # NaN in fp16, bf16, fp32 and fp64
FILL_BYTES = 6 << 30
JUDGED_AT_ONCE = 1 << 26
TOLERANCE = {torch.float16: 1e-2, torch.bfloat16: 1e-2, torch.float32: 1e-4, torch.float64: 1e-10}
FP16, BF16, FP32, FP64 = torch.float16, torch.bfloat16, torch.float32, torch.float64


class Products(TorchDispatchMode):
    """Keeps the shapes of each matrix product and convolution torch makes. In inference mode a composite such as einsum
    arrives whole, so it is taken apart here."""

    def __init__(self):
        super().__init__()
        self.seen = []

    def __torch_dispatch__(self, func, types, args=(), kwargs=None):
        kwargs = kwargs or {}
        if func._can_decompose():
            with self:
                return func.decompose(*args, **kwargs)
        name = func.name().split("::")[-1].split(".")[0]
        if name in ("mm", "bmm", "addmm", "addbmm", "baddbmm", "mv", "addmv", "linear", "dot") or "conv" in name:
            shapes = [tuple(x.shape) for x in args if torch.is_tensor(x)]
            self.seen.append(name + " " + " @ ".join("x".join(map(str, s)) for s in shapes))
        return func(*args, **kwargs)


def nan(size, device="cuda"):
    return torch.full((size // 4,), NAN_BITS, dtype=torch.int32, device=device)


def free_pieces(segments):
    """The sizes to ask for so that each free block is handed out: the allocator keeps requests of 1 MiB or less apart."""
    for segment in segments:
        for block in segment["blocks"]:
            if block["state"] == "inactive":
                size = block["size"]
                most = 1 << 20 if segment["segment_type"] == "small" else size
                yield from [most] * (size // most)
                if size % most:
                    yield size % most


def fill_free_memory(device, elements, dtype):
    """Fills every block the allocator holds free with NaN. False when a tensor like the coming result does not get one.

    A product leaves the library's workspace allocated inside an old block, so filling one new block is not enough."""
    if device == "cpu":
        return True
    torch.cuda.empty_cache()
    pieces = sorted(free_pieces(torch.cuda.memory_snapshot()), reverse=True)
    needed = max(FILL_BYTES // 2, elements * torch.empty(0, dtype=dtype).element_size())
    if not pieces or pieces[0] < needed:
        pieces.insert(0, FILL_BYTES)
    held = [nan(size) for size in pieces + [1 << 20] * 2]
    del held
    return bool(torch.empty(elements, dtype=dtype, device=device).cpu().isnan().all())


def judge(got, want, tolerance, at_once=JUDGED_AT_ONCE):
    """Wrong rows, the first wrong row, rows with a value that is not finite, and the largest finite error.

    Works through `at_once` values at a time: the fp64 copies of a whole wide layer would take tens of GiB."""
    got = got.detach().cpu()
    if got.shape != want.shape:
        sys.exit(f"result is {tuple(got.shape)}, reference is {tuple(want.shape)}")
    low, high = torch.aminmax(want)
    allowed = tolerance * torch.maximum(-low, high)
    wrong, first, not_finite, largest = 0, "-", 0, None
    step = max(1, at_once // want.shape[1])
    for start in range(0, len(want), step):
        piece = got[start:start + step].double()
        off = (piece - want[start:start + step]).abs()
        lost = ~torch.isfinite(piece)
        bad = (lost | ~(off <= allowed)).any(1)
        if first == "-" and bad.any():
            first = start + int(bad.nonzero()[0])
        wrong += int(bad.sum())
        not_finite += int(lost.any(1).sum())
        if not lost.all():
            most = float(off[~lost].max())
            largest = most if largest is None else max(largest, most)
    return wrong, first, not_finite, "-" if largest is None else f"{largest:.3g}"


def measure(call, inputs, want, dtype, device, fill=fill_free_memory):
    """Two calls on `device`: each one's verdict, whether they agree bit for bit, and the products made."""
    tolerance = TOLERANCE[dtype]
    cpu = judge(call(*inputs), want, tolerance)
    if cpu[0]:
        sys.exit(f"the CPU is out of tolerance in {B.name(dtype)}: {cpu}")
    there = [x.to(device) for x in inputs]
    rows, results = [], []
    products = Products()
    for again in (False, True):
        if not fill(device, want.numel(), dtype):
            sys.exit("new tensors do not come from the memory filled with NaN")
        if again:
            got = call(*there)
        else:
            with products:
                got = call(*there)
        rows.append(judge(got, want, tolerance))
        results.append(got.cpu())
        del got
    bits = [x.reshape(-1).contiguous().view(torch.uint8) for x in results]
    return rows, torch.equal(*bits), products.seen


def whole(rows, cols, generator, low, high):
    return torch.randint(low, high, (rows, cols), generator=generator, dtype=torch.int8)


def by_rows(x):
    return x.reshape(-1, x.shape[-1])


def plain(m, k, n, generator):
    """Whole numbers. For k of 256 or less the products sum to 256 at most, so every result is exact in every precision; above
    it bf16 rounds. The reference is exact in fp32 too, which saves half the memory for the widest."""
    low, high = (1, 3) if k <= 64 else (0, 2)
    a, b = whole(m, k, generator, low, high), whole(k, n, generator, low, high)
    exact = FP64 if k <= 256 else FP32
    return a, b, (a.to(exact) @ b.to(exact)).double()


def control_cases(generator):
    for m in (LIMIT, LIMIT + 1, ABOVE):
        a, b, want = plain(m, 64, 8, generator)
        for dtype in (FP16, BF16, FP32):
            yield "control", f"linear {m} x 64 -> 8", dtype, F.linear, (a.to(dtype), b.T.contiguous().to(dtype)), want


def chunk_cases(generator):
    """The layers `rocm_gemm_guard` wraps, TRELLIS.2's heads and its first layer, and widths between, at half of 2^20 rows, one
    more, and 2^20."""
    for k, n in ((64, 6), (64, 7), (64, 8), (128, 8), (256, 8), (64, 9), (64, 12), (64, 16), (32, 1024)):
        for m in (LIMIT // 2, LIMIT // 2 + 1, LIMIT):
            a, b, want = plain(m, k, n, generator)
            for dtype in (FP16, BF16, FP32):
                yield "guard's chunk", f"linear {m} x {k} -> {n}", dtype, F.linear, (a.to(dtype), b.T.contiguous().to(dtype)), want


def wide_cases(generator):
    """The two layers of TRELLIS.2's ConvNeXt blocks, which `rocm_gemm_guard` splits at 2^19 rows in fp32 and 2^21 in
    fp16 and bf16, and widths between the narrow ones and these. Its sparse convolutions are left out: flexgemm.py splits
    them by memory, at 155,344 rows or fewer."""
    for k, n in ((128, 512), (512, 128), (256, 1024), (1024, 256), (64, 17), (64, 24), (64, 32), (64, 48), (64, 64), (128, 64),
                 (128, 128)):
        for m in (LIMIT // 2, LIMIT // 2 + 1, LIMIT, LIMIT + 1, ABOVE):
            a, b, want = plain(m, k, n, generator)
            for dtype in (FP16, BF16, FP32):
                if m * max(k, n) * dtype.itemsize > MOST_BYTES:
                    B.say("wide layer", f"linear {m} x {k} -> {n}", B.name(dtype), "left out: too large")
                else:
                    yield "wide layer", f"linear {m} x {k} -> {n}", dtype, F.linear, (a.to(dtype), b.T.contiguous().to(dtype)), want


def long_layers(device, fill=fill_free_memory, block=65_521):
    """The wide layers at lengths whose reference would not fit in memory: one block of rows, repeated. Each block of the
    result must be the first block's CPU product. The block is prime, so that a row read from a power of two away is another
    row. Prints wrong rows and the first, for two calls."""
    generator = torch.Generator().manual_seed(3334)
    B.say("long", "case", "precision", "wrong rows, call 1", "first wrong, call 1", "wrong rows, call 2", "first wrong, call 2")
    for k, n in ((128, 512), (512, 128), (256, 1024), (1024, 256)):
        a, b, want = plain(block, k, n, generator)
        for m in (2 * LIMIT + 1, 3 * LIMIT + 1, 4 * LIMIT + 1):
            for dtype in (FP16, BF16):
                if m * max(k, n) * dtype.itemsize > MOST_BYTES:
                    B.say("long", f"linear {m} x {k} -> {n}", B.name(dtype), "left out: too large")
                    continue
                x = a.to(dtype).to(device).repeat(-(-m // block), 1)[:m].clone()
                w = b.T.contiguous().to(dtype).to(device)
                found = []
                for _ in range(2):
                    if not fill(device, m * n, dtype):
                        sys.exit("new tensors do not come from the memory filled with NaN")
                    got, wrong, first = F.linear(x, w), 0, "-"
                    for start in range(0, m, block):
                        piece = got[start:start + block]
                        bad = judge(piece, want[:len(piece)], TOLERANCE[dtype])
                        if bad[0] and first == "-":
                            first = start + bad[1]
                        wrong += bad[0]
                    found += [wrong, first]
                    del got, piece
                B.say("long", f"linear {m} x {k} -> {n}", B.name(dtype), *found)
                del x, w


def sweep_cases(generator):
    for k in INNERS:
        for n in WIDTHS:
            for m in LENGTHS:
                if m * max(k, n) > MOST_ELEMENTS:
                    B.say(f"{k} inside, {n} wide", m, "left out: too large")
                    continue
                a, b, want = plain(m, k, n, generator)
                for dtype in (FP32, FP64) if k == n == 3 else (FP32,):
                    x, y = a.to(dtype), b.to(dtype)
                    yield f"long x {k} @ {k} x {n}", m, dtype, torch.matmul, (x, y), want
                    yield (f"{n} x {k} @ {k} x long", m, dtype, lambda p, q: (p @ q).T,
                           (y.T.contiguous(), x.T.contiguous()), want)


def site_cases(generator, sizes=None):
    """ComfyUI's functions. A site that cannot be imported is yielded as its name and the reason."""
    sizes = sizes or {}
    sys.path.insert(0, os.getcwd())
    try:
        from comfy.ldm.moge.geometry import depth_map_to_point_map
    except Exception as why:
        yield "moge geometry.py 50", why
    else:
        for images, h, w in sizes.get("moge", ((1, 512, 512), (1, 512, 1024), (1, 513, 1024), (1, 1024, 1024),
                                               (1, 1024, 1025), (1, 1536, 1536), (1, 2048, 2048), (1, 2049, 2048),
                                               (2, 1024, 1024), (2, 1536, 1536), (4, 1024, 1024), (4, 1024, 1280))):
            depth = 1 + 4 * torch.rand(images, h, w, generator=generator, dtype=FP64)
            focal = 0.8 + torch.rand(images, generator=generator, dtype=FP64)
            k = torch.zeros(images, 3, 3, dtype=FP64)
            k[:, 0, 0], k[:, 1, 1], k[:, 0, 2], k[:, 1, 2], k[:, 2, 2] = focal, focal * w / h, 0.5, 0.5, 1
            want = by_rows(depth_map_to_point_map(depth, k))
            for dtype in (FP32,):
                yield ("moge geometry.py 50", f"{images} x {h} x {w}", dtype,
                       lambda d, m: by_rows(depth_map_to_point_map(d, m)), (depth.to(dtype), k.to(dtype)), want)
    try:
        from comfy.ldm.trellis2 import model as pixal
    except Exception as why:
        yield "pixal3d model.py 739, 770, 782", why
    else:
        turn = torch.tensor([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=FP64)
        scale = torch.tensor([1.25])
        for rows in sizes.get("tokens", (44_586, LIMIT // 2, LIMIT // 2 + 1, 884_736, LIMIT, LIMIT + 1, 2 * LIMIT)):
            grid = 128
            coords = torch.randint(0, grid, (rows, 4), generator=generator, dtype=torch.int32)
            coords[:, 0] = 0
            want = (coords[:, 1:].double() / (grid - 1) * 2 - 1) @ turn.T / 1.25 / 2
            yield ("pixal3d model.py 770", f"{rows} tokens", FP32,
                   lambda c, s: pixal._coords_to_proj_world(c, 128, s)[0], (coords, scale), want)
            camera, angle = torch.eye(4, dtype=FP64)[None], torch.tensor([0.7], dtype=FP64)
            camera[0, 2, 3] = 3
            points = torch.rand(1, rows, 3, generator=generator, dtype=FP64) - 0.5

            def project(p, t, angle):
                return pixal._project_points_to_image(p, t, angle, 1024)[0][0]
            yield ("pixal3d model.py 739", f"{rows} tokens", FP32, project,
                   (points.float(), camera.float(), angle.float()), project(points, camera, angle))
        for side in sizes.get("grid", (16, 64, 81, 101, 102, 128)):
            want = by_rows(pixal._dense_grid_proj_world(side, scale.double(), 1, "cpu", FP64))
            yield ("pixal3d model.py 782", f"{side}^3 = {side ** 3}", FP32,
                   lambda s, side=side: by_rows(pixal._dense_grid_proj_world(side, s, 1, s.device, FP32)), (scale,), want)
    try:
        from comfy_extras.nodes_mesh_postprocess import _apply_model_transform
    except Exception as why:
        yield "rendermesh nodes_mesh_postprocess.py 938, 939", why
    else:
        half = 0.5 ** 0.5
        move = {"scale": {"x": 1.5, "y": 0.5, "z": 2.0}, "position": {"x": 0.25, "y": -1.0, "z": 3.0},
                "quaternion": {"x": 0.0, "y": half, "z": 0.0, "w": half}}
        tilt = dict(move, quaternion={"x": 0.1, "y": 0.5, "z": -0.1, "w": 0.73 ** 0.5})
        for rows in sizes.get("vertices", (LIMIT // 2, LIMIT // 2 + 1, LIMIT, LIMIT + 1, VERTICES)):
            v = torch.rand(rows, 3, generator=generator, dtype=FP64) + 0.1
            for line, normal in ((939, False), (938, True)):
                for turned, how in (("90 degrees", move), ("tilted", tilt)):
                    want = _apply_model_transform(v, how, normal)
                    yield (f"rendermesh nodes_mesh_postprocess.py {line}", f"{rows} vertices, {turned}", FP32,
                           lambda x, how=how, normal=normal: _apply_model_transform(x, how, normal), (v.float(),), want)


def solver_cases(generator, latents=((16, 90, 160), (16, 21, 60, 104), (16, 21, 90, 160))):
    """The tensordot of uni_pc.py and sampling.py's sa_solver: one row per latent element, by one column."""
    for latent in latents:
        for order in (2, 3):
            past = torch.randn(1, order, *latent, generator=generator, dtype=FP64)
            weights = torch.tensor([0.75, -0.5, 0.3][:order], dtype=FP64)

            def call(p, w):
                return torch.tensordot(p, w, dims=([1], [0])).reshape(-1, 1)
            yield ("solver tensordot", f"{past[0, 0].numel()} elements, {order} steps", FP32, call,
                   (past.float(), weights.float()), call(past, weights))


def conv_cases(generator, sizes=None):
    """Last layers of the shapes the lanes' VAEs have, on zeros and ones. In fp32 the 3-D one at 4 x 720 x 1280 asks for
    35.6 GiB of workspace, so it is run at a quarter of the size."""
    side, samples, film, small_film = sizes or (2048, 2_880_000, (4, 720, 1280), (4, 360, 640))
    for label, conv, shape, inner, kernel, out, pad, dtypes in (
            ("1x1, 64 to 1", F.conv2d, (side, side), 64, (1, 1), 1, 0, (FP16, FP32)),
            ("3x3, 128 to 3", F.conv2d, (side, side), 128, (3, 3), 3, 1, (FP16, FP32)),
            ("width 7, 128 to 2", F.conv1d, (samples,), 128, (7,), 2, 3, (FP16, FP32)),
            ("3x3x3, 96 to 3", F.conv3d, film, 96, (3, 3, 3), 3, 1, (FP16,)),
            ("3x3x3, 96 to 3", F.conv3d, small_film, 96, (3, 3, 3), 3, 1, (FP16, FP32))):
        x = torch.randint(0, 2, (1, inner, *shape), generator=generator, dtype=torch.int8)
        w = torch.randint(0, 2, (out, inner, *kernel), generator=generator, dtype=torch.int8)

        def call(a, b, conv=conv, pad=pad):
            return by_rows(conv(a, b, padding=pad).movedim(1, -1))
        want = call(x.float(), w.float()).double()
        for dtype in dtypes:
            yield "convolution", f"{label}, {'x'.join(map(str, shape))}", dtype, call, (x.to(dtype), w.to(dtype)), want


def table(cases, device, fill=fill_free_memory, after_first=lambda: None):
    """Prints each case as it is measured. Returns the sites that could not be imported."""
    B.say("kind", "case", "precision", *(f"{head}, call {n}" for n in (1, 2) for head in
                                         ("wrong rows", "first wrong", "not finite", "largest error")),
          "calls agree", "products made")
    missing = []
    for case in cases:
        if len(case) == 2:
            missing.append(case[0])
            B.say(case[0], "NOT IMPORTED", f"{type(case[1]).__name__}: {case[1]}")
            continue
        kind, label, dtype, call, inputs, want = case
        rows, same, made = measure(call, inputs, want, dtype, device, fill)
        B.say(kind, label, B.name(dtype), *rows[0], *rows[1], "yes" if same else "no", "; ".join(made) or "none seen")
        after_first()
        after_first = lambda: None  # noqa: E731
    return missing


def sweep(found, device, fill=fill_free_memory):
    """One line for each length, then for each product: the longest right one, the shortest wrong one, the first wrong rows."""
    B.say("sweep", "long side", "precision", "wrong rows, call 1", "first wrong", "not finite", "wrong rows, call 2",
          "first wrong", "not finite", "calls agree")
    seen = {}
    for label, m, dtype, call, inputs, want in found:
        rows, same, _ = measure(call, inputs, want, dtype, device, fill)
        B.say(label, m, B.name(dtype), *rows[0][:3], *rows[1][:3], "yes" if same else "no")
        seen.setdefault((label, B.name(dtype)), []).append((m, rows))
    B.say("summary", "precision", "longest right", "shortest wrong", "right above the shortest wrong", "first wrong rows")
    for (label, precision), results in seen.items():
        wrong = [m for m, rows in results if rows[0][0] or rows[1][0]]
        right = [m for m, _ in results if m not in wrong]
        B.say(label, precision, max(right, default="-"), min(wrong, default="-"),
              ",".join(str(m) for m in right if wrong and m > min(wrong)) or "none",
              ",".join(map(str, sorted({r[1] for _, rows in results for r in rows} - {"-"}))) or "none")


PARTS = {"control": control_cases, "chunk": chunk_cases, "wide": wide_cases, "sites": site_cases, "solver": solver_cases,
         "conv": conv_cases}


def cases(generator, parts):
    for part in parts:
        if part in PARTS:
            yield from PARTS[part](generator)


def small_cases(generator):
    yield from site_cases(generator, {"moge": ((2, 3, 5),), "tokens": (7,), "grid": (4,), "vertices": (9,)})
    yield from solver_cases(generator, ((2, 3, 4),))
    yield from conv_cases(generator, (8, 50, (2, 5, 6), (2, 3, 4)))


def on_the_cpu():
    """ComfyUI asks for a GPU as it is imported, unless told."""
    sys.path.insert(0, os.getcwd())
    try:
        from comfy.cli_args import args
        args.cpu = True
    except ImportError:
        pass


def restart(folder, script=__file__):
    env = {key: value for key, value in os.environ.items() if key != "LD_LIBRARY_PATH"}
    env.update(PYTHONPATH=folder, REPRO_GEMM_STARTED="1")
    os.execve(sys.executable, [sys.executable, os.path.abspath(script), *sys.argv[1:]], env)


def start(script=__file__):
    """Moves to the torch of --site-packages, if given, and names the build. Returns the other arguments and the libraries."""
    args = sys.argv[1:]
    folder = None
    if "--site-packages" in args:
        at = args.index("--site-packages")
        folder = args[at + 1]
        if "REPRO_GEMM_STARTED" not in os.environ:
            restart(folder, script)
        del args[at:at + 2]
    B.say("torch", torch.__version__, "hip", torch.version.hip, "from", os.path.dirname(torch.__file__))
    libraries = B.loaded()
    for path in libraries:
        B.say("loaded", path)
    if folder:
        strays = B.outside(folder, torch.__file__, libraries)
        if strays or not libraries:
            sys.exit(f"not all from {folder}: {strays or 'no HIP or BLAS library is loaded'}")
    sys.argv = sys.argv[:1]
    return args, libraries


def main():
    args, libraries = start()
    parts = args[args.index("--parts") + 1].split(",") if "--parts" in args else [*PARTS, "sweep", "long"]
    if unknown := [part for part in parts if part not in PARTS and part not in ("sweep", "long")]:
        sys.exit(f"no such part: {','.join(unknown)}")
    generator = torch.Generator().manual_seed(3334)
    with torch.inference_mode():
        if "--check" in args:
            on_the_cpu()
            missing = table(small_cases(generator), "cpu")
        else:
            B.say("device", torch.cuda.get_device_name(0))
            missing = table(cases(generator, parts), "cuda", after_first=lambda: [
                B.say("loaded by the first product", path) for path in B.loaded() if path not in libraries])
            if "sweep" in parts:
                sweep(sweep_cases(generator), "cuda")
            if "long" in parts:
                long_layers("cuda")
    B.say("finished", f"{len(missing)} not imported")
    sys.exit(1 if missing and "--missing-ok" not in args else 0)


if __name__ == "__main__":
    main()
