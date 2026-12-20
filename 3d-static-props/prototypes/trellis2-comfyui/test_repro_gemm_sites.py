#!/usr/bin/env python3
"""Tests for repro_gemm_sites.py, CPU only, plain `python3 test_repro_gemm_sites.py`, no pytest. Needs torch.

Stand-ins are right on their first call, the CPU reference's, and wrong afterwards, as a faulty card would be.
"""
import io
import subprocess
import sys
import tempfile
import types
from contextlib import redirect_stdout
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import moge_step as M  # noqa: E402
import repro_gemm_sites as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""), flush=True)
    if not cond:
        FAILS.append(name)


def after_the_first(change):
    """x @ y, then `change(result, call number)` on every call but the first."""
    count = [0]

    def call(x, y):
        out = x @ y
        count[0] += 1
        if count[0] > 1:
            change(out, count[0])
        return out
    return call


def set_row(row, value):
    def change(out, _):
        out[row] = value
    return change


a, b = torch.arange(1, 22.).reshape(7, 3), torch.eye(3) * 2
want = a.double() @ b.double()


def run(call, dtype=torch.float32, **kw):
    return R.measure(call, (a.to(dtype), b.to(dtype)), want, dtype, "cpu", **kw)


rows, same, made = run(torch.matmul)
check("a right product shows nothing wrong", rows == [(0, "-", 0, "0")] * 2 and same, rows)
check("the product made is named with its shapes", made == ["mm 7x3 @ 3x3"], made)
rows, same, _ = run(after_the_first(set_row(6, float("nan"))))
check("a last row never written shows, as not finite", rows == [(1, 6, 1, "0")] * 2, rows)
rows, same, _ = run(after_the_first(set_row(4, 5.0)))
check("a wrong finite row shows, and is not called not finite", [r[:3] for r in rows] == [(1, 4, 0)] * 2 and same, rows)
check("its error is the largest one", rows[0][3] == "25", rows[0])
rows, same, _ = run(after_the_first(lambda out, _: out[2::3].fill_(0)))
check("of two wrong rows, the first is named", [r[:2] for r in rows] == [(2, 2)] * 2, rows)
rows, same, _ = run(after_the_first(lambda out, n: out[2].fill_(n)))
check("two calls that differ are said to differ", not same and [r[0] for r in rows] == [1, 1], (rows, same))
rows, same, _ = run(after_the_first(lambda out, n: out[0].fill_(9) if n == 3 else None))
check("a fault in the second call only is seen", [r[0] for r in rows] == [0, 1] and not same, rows)

for error, wrong in ((0.9e-4, 0), (1.1e-4, 1)):
    got = want.float()
    got[3, 0] += error * float(want.max())
    check(f"{error} of the largest value: {wrong} wrong rows in fp32", R.judge(got, want, R.TOLERANCE[torch.float32])[0] == wrong)

got = torch.rand(23, 3, generator=torch.Generator().manual_seed(1))
truth = got.double()
got[4, 1], got[11, 2], got[12, 0], got[22, 0] = 9, float("nan"), float("-inf"), 2
for at_once in (1, 3, 12, 15, 33, 36, 69, 1000):
    check(f"judged {at_once} values at a time, the verdict on the whole is the same",
          R.judge(got, truth, 1e-4, at_once) == (4, 4, 2, f"{float(9 - truth[4, 1]):.3g}"), R.judge(got, truth, 1e-4, at_once))
check("the tolerance is a share of the whole reference's largest value, whichever sign and block it is in", all(
    R.judge(torch.tensor([[1.5], [1.0], [x]]), torch.tensor([[1.0], [1.0], [x]]).double(), 1e-2, n)[0] == (abs(x) < 50)
    for x in (-100.0, 100.0, 2.0, -2.0) for n in (1, 2, 3)))
check("nothing finite gives no largest error", R.judge(torch.full((4, 2), float("nan")), torch.ones(4, 2).double(), 1e-4, 2) == (4, 0, 4, "-"))


def stopped(what):
    try:
        what()
    except SystemExit as e:
        return str(e)
    except Exception as e:
        return f"not stopped: {e!r}"
    return "nothing"


check("the tolerances", R.TOLERANCE == {R.FP16: 1e-2, R.BF16: 1e-2, R.FP32: 1e-4, R.FP64: 1e-10}, R.TOLERANCE)
check("a CPU result out of tolerance stops the run", stopped(
    lambda: run(lambda x, y: x @ y + 1)).startswith("the CPU is out of tolerance in float32"))
check("a fill that did not take stops the run", stopped(
    lambda: run(torch.matmul, fill=lambda *_: False)) == "new tensors do not come from the memory filled with NaN")
check("a result of another shape stops the run", stopped(lambda: run(lambda x, y: (x @ y)[:5])).startswith("result is (5, 3)"))
fills = []
run(torch.matmul, fill=lambda *given: fills.append(given) or True)
check("the memory is filled before each call, for a result of that size", fills == [("cpu", 21, torch.float32)] * 2, fills)
check("every free block is asked for, small ones in pieces of 1 MiB at most", list(R.free_pieces([
    {"segment_type": "large", "blocks": [{"size": 16 << 20, "state": "inactive"}, {"size": 80 << 20, "state": "active_allocated"},
                                         {"size": 5000 << 20, "state": "inactive"}]},
    {"segment_type": "small", "blocks": [{"size": 1024, "state": "active_allocated"}, {"size": 2096128, "state": "inactive"},
                                         {"size": 512, "state": "inactive"}]}]))
      == [16 << 20, 5000 << 20, 1 << 20, 2096128 - (1 << 20), 512])
bits = torch.full((8,), R.NAN_BITS, dtype=torch.int32)
check("the fill is NaN in every precision", all(bool(bits.view(d).isnan().all()) for d in R.TOLERANCE))

for inference in (False, True):
    with torch.inference_mode(inference), R.Products() as products:
        torch.einsum("...ij,hwj->...hwi", torch.rand(1, 3, 3), torch.rand(4, 5, 3))
        torch.nn.functional.linear(torch.rand(6, 3), torch.rand(2, 3))
        torch.nn.functional.conv2d(torch.rand(1, 2, 4, 4), torch.rand(1, 2, 1, 1))
    check(f"an einsum's, a linear layer's and a convolution's products are seen{' in inference mode' * inference}",
          products.seen[0] in ("bmm 1x3x3 @ 1x3x20", "bmm 1x20x3 @ 1x3x3") and products.seen[1] == "mm 6x3 @ 3x2"
          and "conv" in products.seen[2] and len(products.seen) == 3, products.seen)

def stand_in(name, **functions):
    """A module of that name, its parents included, for `from name import ...`."""
    parts = name.split(".")
    for i in range(1, len(parts) + 1):
        whole = ".".join(parts[:i])
        sys.modules.setdefault(whole, types.ModuleType(whole)).__path__ = []
        if i > 1:
            setattr(sys.modules[".".join(parts[:i - 1])], parts[i - 1], sys.modules[whole])
    vars(sys.modules[name]).update(functions)


before = set(sys.modules)
stand_in("comfy.ldm.moge.geometry", depth_map_to_point_map=lambda d, k: d[..., None])
stand_in("comfy.ldm.trellis2.model", _coords_to_proj_world=None, _project_points_to_image=lambda p, *_: (p, None),
         _dense_grid_proj_world=lambda side, *_: torch.zeros(1, 3))
stand_in("comfy_extras.nodes_mesh_postprocess", _apply_model_transform=lambda v, *_: v)
sites = [c[:3] for c in R.site_cases(torch.Generator().manual_seed(1))]
for module in set(sys.modules) - before:
    del sys.modules[module]
half, whole_, crate = 524_288, 1_048_576, 13_205_794
check("the sites' own sizes", sites == [(name, size, R.FP32) for name, size in (
    *(("moge geometry.py 50", s) for s in ("1 x 512 x 512", "1 x 512 x 1024", "1 x 513 x 1024", "1 x 1024 x 1024", "1 x 1024 x 1025",
                                          "1 x 1536 x 1536", "1 x 2048 x 2048", "1 x 2049 x 2048", "2 x 1024 x 1024",
                                          "2 x 1536 x 1536", "4 x 1024 x 1024", "4 x 1024 x 1280")),
    *((f"pixal3d model.py {line}", f"{n} tokens") for n in (44_586, half, half + 1, 884_736, whole_, whole_ + 1, 2 * whole_)
      for line in (770, 739)),
    *(("pixal3d model.py 782", f"{n}^3 = {n ** 3}") for n in (16, 64, 81, 101, 102, 128)),
    *((f"rendermesh nodes_mesh_postprocess.py {line}", f"{n} vertices, {how}") for n in (half, half + 1, whole_, whole_ + 1, crate)
      for line in (939, 938) for how in ("90 degrees", "tilted")))], sites)
check("the solvers' latents", [torch.Size(x).numel() for x in R.solver_cases.__defaults__[0]] == [230_400, 2_096_640, 4_838_400])
real, asked = R.F, []


def no_convolution(x, w, padding):
    asked.append((tuple(x.shape[1:]), tuple(w.shape), padding))
    return torch.zeros(1, w.shape[0], *([1] * (x.dim() - 2)))


R.F = types.SimpleNamespace(conv1d=no_convolution, conv2d=no_convolution, conv3d=no_convolution)
list(R.conv_cases(torch.Generator().manual_seed(1)))
R.F = real
check("the convolutions' own sizes", asked == [
    ((64, 2048, 2048), (1, 64, 1, 1), 0), ((128, 2048, 2048), (3, 128, 3, 3), 1), ((128, 2_880_000), (2, 128, 7), 3),
    ((96, 4, 720, 1280), (3, 96, 3, 3, 3), 1), ((96, 4, 360, 640), (3, 96, 3, 3, 3), 1)], asked)

check("the lengths measured", R.LENGTHS == (262_144, 262_145, 524_288, 524_289, 1_048_576, 1_048_577, 1_577_827, 2_097_153,
                                             4_194_305, 13_205_794))
check("every length runs for the 3x3 and 4x4 products", all(m * 4 <= R.MOST_ELEMENTS for m in R.LENGTHS))
R.LIMIT, R.ABOVE, R.LENGTHS = 40, 97, (70, 99, 2000)
R.MOST_ELEMENTS = 99 * 64
control = list(R.control_cases(torch.Generator().manual_seed(1)))
check("the control: 8 outputs, three precisions, at, just above and well above the limit", [c[1:3] for c in control]
      == [(f"linear {m} x 64 -> 8", d) for m in (40, 41, 97) for d in (R.FP16, R.BF16, R.FP32)])
chunks = list(R.chunk_cases(torch.Generator().manual_seed(1)))
three = (R.FP16, R.BF16, R.FP32)
check("the guard's chunk: the layers it wraps and widths between, at half, one more, and a whole one, three precisions",
      [c[1:3] for c in chunks] == [(f"linear {m} x {k} -> {n}", d) for k, n in (
          (64, 6), (64, 7), (64, 8), (128, 8), (256, 8), (64, 9), (64, 12), (64, 16), (32, 1024)) for m in (20, 21, 40) for d in three])
check("the largest result fits in the filled memory", R.MOST_BYTES < R.FILL_BYTES)
R.MOST_BYTES = 97 * 512 * 2
with redirect_stdout(io.StringIO()) as out:
    wide = list(R.wide_cases(torch.Generator().manual_seed(1)))
check("the wide layers left out are named", out.getvalue().splitlines() == [
    f"wide layer\tlinear {m} x {k} -> {n}\t{R.B.name(d)}\tleft out: too large" for k, n in (
        (128, 512), (512, 128), (256, 1024), (1024, 256)) for m in (20, 21, 40, 41, 97) for d in three
    if m * max(k, n) * d.itemsize > R.MOST_BYTES], out.getvalue())
check("the wide layers: at half, one more, at and above the limit, three precisions, those too large left out", [c[1:3] for c in wide]
      == [(f"linear {m} x {k} -> {n}", d) for k, n in (
          (128, 512), (512, 128), (256, 1024), (1024, 256), (64, 17), (64, 24), (64, 32), (64, 48), (64, 64),
          (128, 64), (128, 128)) for m in (20, 21, 40, 41, 97) for d in three if m * max(k, n) * d.itemsize <= R.MOST_BYTES])
check("each is right on the CPU, in fp32 to the bit", all(
    R.judge(call(*inputs), want, R.TOLERANCE[d])[0] == 0 and (d != R.FP32 or torch.equal(call(*inputs).double(), want))
    for _, _, d, call, inputs, want in wide))
check("--parts picks the parts in the order given", [c[0] for c in R.cases(torch.Generator().manual_seed(1), ["chunk", "sweep", "control"])]
      == ["guard's chunk"] * 81 + ["control"] * 9)
with redirect_stdout(io.StringIO()) as out:
    found = list(R.sweep_cases(torch.Generator().manual_seed(1)))
check("the sweep's lengths left out are named", out.getvalue().splitlines() == [
    f"{k} inside, {n} wide\t{m}\tleft out: too large" for k in (3, 4, 64) for n in (1, 3, 8, 16, 17, 32, 64)
    for m in (70, 99, 2000) if m * max(k, n) > 6336], out.getvalue())
check("the sweep: each inner and width at each length that fits, both ways round, fp64 for 3 by 3 only",
      {c[:3] for c in found} == {
          (label, m, d) for k in (3, 4, 64) for n in (1, 3, 8, 16, 17, 32, 64) for m in (70, 99, 2000)
          if m * max(k, n) <= 6336 for d in ((R.FP32, R.FP64) if k == n == 3 else (R.FP32,))
          for label in (f"long x {k} @ {k} x {n}", f"{n} x {k} @ {k} x long")} and len(found) == len({c[:3] for c in found}))
check("every plain product is exact on the CPU, long side first", all(
    torch.equal(call(*inputs).double(), want) and inputs[0].dtype == dtype for _, _, dtype, call, inputs, want in control + chunks + found)
    and all(c[5].shape[0] == c[1] for c in found))
check("no sum passes what bf16 holds", max(float(c[5].max()) for c in control + chunks) <= 256)
check("the wide ones are few rows by many columns", all(
    (c[4][1].shape[1] == c[1]) == c[0].endswith("long") for c in found))

with redirect_stdout(io.StringIO()) as out:
    R.sweep([("p", m, torch.float32, torch.matmul if m in (5, 8) else after_the_first(set_row(6, 0.)), (a, b), want)
             for m in (5, 6, 7, 8)], "cpu")
lines = [line.split("\t") for line in out.getvalue().splitlines()]
check("the sweep's lines", lines[1:3] == [["p", "5", "float32", "0", "-", "0", "0", "-", "0", "yes"],
                                          ["p", "6", "float32", "1", "6", "0", "1", "6", "0", "yes"]], lines)
check("its summary: longest right, shortest wrong, what is right above that, and where",
      lines[-1] == ["p", "float32", "8", "6", "8", "6"], lines[-1])
with redirect_stdout(io.StringIO()) as out:
    R.sweep([("p", 6, torch.float32, after_the_first(lambda out, n: out[0].fill_(9) if n == 3 else None), (a, b), want)], "cpu")
check("a length wrong in the second call only is wrong in the summary",
      out.getvalue().splitlines()[-1].split("\t") == ["p", "float32", "-", "6", "none", "0"], out.getvalue())

R.MOST_BYTES = 121 * 1024 * 2
real, fills = R.F, []
for spoilt_calls, where in (((), ""), ((1, 2), ", a spoilt row found by its place"), ((2,), ", and in the second call only")):
    count = [0]

    def linear(x, w):
        out = x @ w.T
        count[0] += 1
        if len(x) == 121 and 2 - count[0] % 2 in spoilt_calls:
            out[83] = float("nan")
        return out
    R.F = types.SimpleNamespace(linear=linear)
    with redirect_stdout(io.StringIO()) as out:
        R.long_layers("cpu", fill=lambda *given: fills.append(given[1:]) or True, block=16)
    lines = [line.split("\t") for line in out.getvalue().splitlines()][1:]
    result = [x for call in (1, 2) for x in (["1", "83"] if call in spoilt_calls else ["0", "-"])]
    check(f"the long layers, in two precisions and two calls{where}", lines == [
        ["long", f"linear {m} x {k} -> {n}", d, *(["left out: too large"] if m * max(k, n) > 121 * 1024
                                                  else result if m == 121 else ["0", "-"] * 2)]
        for k, n in ((128, 512), (512, 128), (256, 1024), (1024, 256)) for m in (81, 121, 161) for d in ("float16", "bfloat16")],
          lines)
check("the memory is filled before each of their calls", fills[:4] == [(81 * 512, d) for d in (R.FP16, R.FP16, R.BF16, R.BF16)], fills[:4])


def from_the_start(x, w):
    out = x @ w.T
    out[40:] = out[:-40].clone()
    return out


R.F = types.SimpleNamespace(linear=from_the_start)
with redirect_stdout(io.StringIO()) as out:
    R.long_layers("cpu", fill=lambda *given: True, block=15)
lines = [line.split("\t") for line in out.getvalue().splitlines()][1:]
check("a row computed from one a limit away is wrong, as the block does not divide the limit",
      all(x[3:] in (["left out: too large"], [str(int(x[1].split()[1]) - 40), "40"] * 2) for x in lines), lines)
check("nor does the block the card gets", all(size % R.long_layers.__defaults__[1] for size in (1 << 19, 1 << 20, 1 << 21, 1 << 22)))
R.F = real

segments, asked = [], []
R.torch = types.SimpleNamespace(cuda=types.SimpleNamespace(empty_cache=lambda: None, memory_snapshot=lambda: segments),
                                empty=lambda n, dtype, device="cpu": last[0][:n].to(dtype))
nan_, R.nan = R.nan, asked.append
for label, last, good in (("not from the filled memory", [torch.zeros(9)], False), ("with one value from elsewhere", [torch.full((9,), float("nan"))], False),
                          ("all from the filled memory", [torch.full((9,), float("nan"))], True)):
    if "one" in label:
        last[0][4] = 1.0
    asked.clear()
    check(f"the fill's own check, a new tensor {label}: {good}", R.fill_free_memory("card", 9, torch.float32) is good and asked)
gib = 1 << 30
for free, rows, sizes in ((4, gib, [4 * gib]), (4, gib + 1, [6 * gib, 4 * gib]), (2, 9, [6 * gib, 2 * gib])):
    segments[:] = [{"segment_type": "large", "blocks": [{"size": free * gib, "state": "inactive"}]}]
    asked.clear()
    R.fill_free_memory("card", rows, torch.float32)
    check(f"a free block of {free} GiB and a result of {rows} fp32 values: {len(sizes) - 1} new block", asked == sizes + [1 << 20] * 2, asked)
R.torch, R.nan = torch, nan_

solver = list(R.solver_cases(torch.Generator().manual_seed(1), ((2, 3, 4),)))
check("the solver's product is one row per element by one column", [c[5].shape for c in solver] == [(24, 1)] * 2)
with R.Products() as products:
    solver[1][3](*solver[1][4])
check("and is made as elements x steps @ steps x 1", products.seen == ["mm 24x3 @ 3x1"], products.seen)

convs = list(R.conv_cases(torch.Generator().manual_seed(1), (8, 50, (2, 5, 6), (2, 3, 4))))
check("nine convolutions, one row per pixel or sample, the large film in fp16 only", [(tuple(c[5].shape), c[2]) for c in convs]
      == [(shape, d) for shape in ((64, 1), (64, 3), (50, 2)) for d in (R.FP16, R.FP32)]
      + [((60, 3), R.FP16), ((24, 3), R.FP16), ((24, 3), R.FP32)])
check("each is exact on the CPU in fp32", all(torch.equal(c[3](*c[4]).double(), c[5]) for c in convs if c[2] == R.FP32))

with redirect_stdout(io.StringIO()) as out:
    missing = R.table([("a site", ImportError("no module")),
                       ("kind", "case", torch.float32, after_the_first(set_row(1, float("inf"))), (a, b), want)], "cpu")
lines = [line.split("\t") for line in out.getvalue().splitlines()]
check("a site not imported is named, and the rest still runs", missing == ["a site"]
      and lines[1] == ["a site", "NOT IMPORTED", "ImportError: no module"] and lines[2][:3] == ["kind", "case", "float32"], lines)
check("the printed verdicts", lines[2][3:] == ["1", "1", "1", "0"] * 2 + ["yes", "mm 7x3 @ 3x3"], lines[2])

for extra, code in (((), 1), (("--missing-ok",), 0)):
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run([sys.executable, str(HERE / "repro_gemm_sites.py"), "--check", *extra], cwd=empty,
                              capture_output=True, text=True)
    check(f"without ComfyUI, --check {' '.join(extra)} names the three sites and exits {code}",
          done.returncode == code and done.stdout.count("NOT IMPORTED") == 3 and "finished\t3 not imported" in done.stdout,
          (done.returncode, done.stdout[-400:], done.stderr[-400:]))

with tempfile.TemporaryDirectory() as empty:
    other = subprocess.run([sys.executable, str(HERE / "repro_gemm_sites.py"), "--check", "--site-packages", empty],
                           cwd=HERE, capture_output=True, text=True)
check("a torch from outside --site-packages stops the run before any case",
      other.returncode == 1 and f"not all from {empty}" in other.stderr and "kind\t" not in other.stdout, other)

done = subprocess.run([sys.executable, str(HERE / "repro_gemm_sites.py"), "--parts", "control,swep"], capture_output=True, text=True)
check("a part that does not exist is refused", done.returncode == 1 and "no such part: swep" in done.stderr, done)


def project(depth, k):
    return torch.einsum("...ij,hwj->...hwi", k, torch.ones(*depth.shape[-2:], 3, dtype=depth.dtype)) * depth[..., None]


def spoilt(depth, k):
    points = project(depth, k)
    points[0, 1, 2] = float("nan")
    return points


depth, k = torch.rand(1, 3, 4) + 1, torch.eye(3)[None]
for name, seen_by, wrong in (("right", project, (0, "-", 0)), ("spoilt", spoilt, (1, 6, 1))):
    kept, filled = [], []
    given = M.watch(seen_by, kept, fill=lambda *given: filled.append(given) or True)(depth, k)
    check(f"moge_step: a {name} projection is passed on and judged", filled == [("cpu", 36, torch.float32)] and len(kept) == 1
          and torch.equal(given, kept[0][2]) | (name == "spoilt") and M.verdict(project, *kept[0])[:3] == wrong, kept)
depth[0, 0, 0] = 1e6
points = project(depth, k)
points[0, 1, 1] *= 1.01
check("moge_step: an error on a near pixel is seen beside a far one", M.verdict(project, depth, k, points)[:3] == (1, 5, 0))
check("moge_step: a fill that did not take stops it", stopped(
    lambda: M.watch(project, [], fill=lambda *_: False)(depth, k)) == "new tensors do not come from the memory filled with NaN")

print(f"{len(FAILS)} failed" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
