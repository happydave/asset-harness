#!/usr/bin/env python3
"""Tests for repro_gemm_sites.py, CPU only, plain `python3 test_repro_gemm_sites.py`, no pytest. Needs torch.

Stand-ins are right on their first call, the CPU reference's, and wrong afterwards, as a faulty card would be.
"""
import io
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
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
rows, same, _ = run(after_the_first(lambda out, n: out[2].fill_(n)))
check("two calls that differ are said to differ", not same and [r[0] for r in rows] == [1, 1], (rows, same))
rows, same, _ = run(after_the_first(lambda out, n: out[0].fill_(9) if n == 3 else None))
check("a fault in the second call only is seen", [r[0] for r in rows] == [0, 1] and not same, rows)

for error, wrong in ((0.9e-4, 0), (1.1e-4, 1)):
    got = want.float()
    got[3, 0] += error * float(want.max())
    check(f"{error} of the largest value: {wrong} wrong rows in fp32", R.judge(got, want, R.TOLERANCE[torch.float32])[0] == wrong)


def stopped(what):
    try:
        what()
    except SystemExit as e:
        return str(e)
    return "nothing"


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

check("the lengths measured", R.LENGTHS == (262_144, 262_145, 524_288, 524_289, 1_048_576, 1_048_577, 1_577_827, 2_097_153,
                                             4_194_305, 13_205_794))
check("every length runs for the 3x3 and 4x4 products", all(m * 4 <= R.MOST_ELEMENTS for m in R.LENGTHS))
R.LIMIT, R.ABOVE, R.LENGTHS = 40, 97, (70, 99, 2000)
R.MOST_ELEMENTS = 99 * 64
control = list(R.control_cases(torch.Generator().manual_seed(1)))
check("the control: 8 outputs, three precisions, at, just above and well above the limit", [c[1:3] for c in control]
      == [(f"linear {m} x 64 -> 8", d) for m in (40, 41, 97) for d in (R.FP16, R.BF16, R.FP32)])
chunks = list(R.chunk_cases(torch.Generator().manual_seed(1)))
check("the guard's chunk: five heads at half a chunk, one more, and a whole one, three precisions", [c[1:3] for c in chunks]
      == [(f"linear {m} x {k} -> {n}", d) for k, n in ((64, 6), (64, 7), (64, 8), (128, 8), (256, 8)) for m in (20, 21, 40)
          for d in (R.FP16, R.BF16, R.FP32)])
found = list(R.sweep_cases(torch.Generator().manual_seed(1)))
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

import moge_step as M  # noqa: E402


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
check("moge_step: a fill that did not take stops it", stopped(
    lambda: M.watch(project, [], fill=lambda *_: False)(depth, k)) == "new tensors do not come from the memory filled with NaN")

print(f"{len(FAILS)} failed" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
