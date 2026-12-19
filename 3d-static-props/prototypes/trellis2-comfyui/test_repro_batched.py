#!/usr/bin/env python3
"""Tests for repro_batched.py, CPU only, plain `python3 test_repro_batched.py`, no pytest. Needs torch.

Broken products stand in for the card's: one that stops part way through the batch, and one that pairs each matrix with
its neighbour's. The table must show each of them, and must show nothing wrong for the CPU's own product.
"""
import io
import sys
from contextlib import redirect_stdout
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repro_batched as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""), flush=True)
    if not cond:
        FAILS.append(name)


def stops_at(limit):
    """A bmm that writes only the first `limit` results, and returns zeros past them when it makes the buffer."""
    def bmm(x, y, out=None):
        out = torch.zeros(x.shape[0], x.shape[1], y.shape[2], dtype=x.dtype) if out is None else out
        out[:limit] = torch.bmm(x[:limit], y[:limit])
        return out
    return bmm


def mispairs(x, y, out=None):
    got = torch.bmm(x, y.roll(1, 0))
    return got if out is None else out.copy_(got)


def cell(shape, batch, bmm=torch.bmm, make=R.operands):
    a, b = make(shape, batch, torch.Generator().manual_seed(1))
    want = torch.bmm(a.double(), b.double())
    return {R.name(d): R.measure(a, b, want, d, "cpu", bmm) for d in R.PRECISIONS}


for shape in R.SHAPES:
    got = cell(shape, 3000)
    check(f"{shape}: the CPU's product is right in every precision", all(r[0] == r[3] == r[6] == 0 for r in got.values()), got)


def odd(shape, batch, generator):
    m, k, n = shape
    return (torch.full((batch, m, k), 3, dtype=torch.int8), torch.ones((batch, k, n), dtype=torch.int8))


got = cell((1, 101, 1), 5, make=odd)
check("303, which bfloat16 cannot hold, is seen as wrong there and nowhere else",
      [r[0] for r in got.values()] == [0, 5, 0, 0], got)

for shape in ((1, 4, 1), (1, 4, 4), (3, 3, 1)):
    got = cell(shape, 65537, stops_at(65536))
    check(f"{shape}: a stop at 65,536 shows as index 65,536 at 65,537",
          all(r == (1, 65536, 65535, 1, 65536, 65535, 1) for r in got.values()), got)
    got = cell(shape, 65536, stops_at(65536))
    check(f"{shape}: and nothing is wrong at 65,536", all(r[0] == r[3] == 0 for r in got.values()), got)
    got = cell(shape, 65536, stops_at(65535))
    check(f"{shape}: a stop at 65,535 shows at a batch of 65,536",
          all(r == (1, 65535, 65534, 1, 65535, 65534, 1) for r in got.values()), got)

for shape in ((1, 64, 81), (1, 81, 64)):
    got = cell(shape, 500, mispairs)
    check(f"{shape}: mispaired matrices are all seen", all(r[0] == r[3] == 500 and r[6] == 0 for r in got.values()), got)


def moves(x, y, out=None):
    got = torch.bmm(x, y)
    if out is None:
        return got
    out.data = got
    return out


try:
    cell((1, 4, 1), 5, moves)
    stopped = "nothing"
except SystemExit as e:
    stopped = str(e)
check("a result put in another buffer stops the run", stopped == "bmm moved the result buffer", stopped)


def devices(x, y, out=None):
    seen.append(x.device.type == y.device.type == "meta" and (out is None or out.device.type == "meta"))
    if out is not None:
        raise StopIteration
    return torch.zeros(x.shape[0], x.shape[1], y.shape[2])


seen = []
try:
    R.measure(torch.ones(2, 1, 1), torch.ones(2, 1, 1), torch.ones(2, 1, 1).double(), torch.float32, "meta", devices)
except StopIteration:
    pass
check("both products run on the device asked for", seen == [True, True], seen)

check("the measured grid", R.SHAPES == ((1, 4, 1), (1, 4, 4), (3, 3, 1), (3, 3, 3), (4, 4, 4), (1, 16, 16), (1, 32, 32),
                                        (1, 64, 64), (64, 64, 64), (1, 64, 81), (1, 81, 64))
      and R.BATCHES == (65535, 65536, 65537, 131072, 200_000, 1_048_577)
      and R.PRECISIONS == (torch.float16, torch.bfloat16, torch.float32, torch.float64))

grid, measured = (R.SHAPES, R.BATCHES, R.MOST_ELEMENTS), R.measure
R.SHAPES, R.BATCHES, R.MOST_ELEMENTS = ((1, 1, 1), (9, 1, 9), (9, 9, 1), (1, 9, 9)), (2, 3), 200
check("a cell is skipped for a large operand or a large result",
      [runs for _, _, runs in R.cells()] == [True, True, True, False, True, False, True, False], list(R.cells()))
R.SHAPES, R.BATCHES, R.MOST_ELEMENTS = ((1, 4, 1), (3, 3, 3)), (5, 6, 7, 9), grid[2]
products, asked = [], []


def stops_at_six_but_not_in_fp64(x, y, out=None):
    products.append(x.dtype)
    return (torch.bmm if x.dtype == torch.float64 else stops_at(6))(x, y, out=out)


def on_the_cpu(a, b, want, dtype, device, bmm):
    asked.append(device)
    return measured(a, b, want, dtype, "cpu", bmm)


R.measure = on_the_cpu
with redirect_stdout(io.StringIO()) as out:
    R.table("cuda", stops_at_six_but_not_in_fp64)
rows = [tuple(line.split("\t")) for line in out.getvalue().splitlines()]
want = []
for shape in ("1 x 4 x 1", "3 x 3 x 3"):
    for batch in (5, 6, 7, 9):
        for dtype in ("float16", "bfloat16", "float32", "float64"):
            wrong = 0 if dtype == "float64" else max(0, batch - 6)
            counts = (str(wrong), "6" if wrong else "-", str(5 if wrong else batch - 1))
            want.append((dtype, shape, str(batch), *counts, *counts, str(wrong)))
check("the table prints what was measured", rows[1:33] == want, rows[1:33])
check("the summary: the last right batch, the first wrong one, and the first wrong index", rows[34:] == [
    (dtype, shape, *(("9", "-") if dtype == "float64" else ("6", "7", "6")))
    for dtype in ("bfloat16", "float16", "float32", "float64") for shape in ("1 x 4 x 1", "3 x 3 x 3")], rows[34:])
check("each row's products are made in its own precision", products == [d for d in R.PRECISIONS for _ in "xy"] * 8, products)
check("the table measures on the device it is given", set(asked) == {"cuda"}, set(asked))
R.SHAPES, R.BATCHES, R.MOST_ELEMENTS = grid
R.measure = lambda a, b, want, dtype, device, bmm: (0, "-", 1, 0, "-", 1, 0)
R.operands = lambda shape, batch, generator: (torch.zeros(1, 1, 1), torch.zeros(1, 1, 1))
with redirect_stdout(io.StringIO()) as out:
    R.table("cpu")
R.measure = measured
rows = [line.split("\t") for line in out.getvalue().splitlines()]
body = rows[1:next(i for i, row in enumerate(rows) if row[0] == "summary")]
check("every cell is printed once, run or skipped", len(body) == 4 * 11 * 6 == len({tuple(r[:3]) for r in body}), len(body))
skipped = {tuple(r[1:3]) for r in body if r[3].startswith("skipped")}
check("skipped: exactly the cells past 2^29 elements", skipped == {
    (" x ".join(map(str, s)), str(b)) for s in R.SHAPES for b in R.BATCHES
    if b * max(s[0] * s[1], s[1] * s[2], s[0] * s[2]) > 2**29} and len(skipped) > 0, skipped)
check("each shape runs at 65,536 and 65,537", not {b for _, b in skipped} & {"65535", "65536", "65537"}, skipped)

check("outside: a library elsewhere is named", R.outside("/a/b", "/a/b/torch/__init__.py", ["/a/b/torch/lib/x.so", "/opt/rocm/lib/y.so"])
      == ["/opt/rocm/lib/y.so"])
check("outside: a folder with the same beginning does not count", R.outside("/a/b", "/a/bc/torch/__init__.py", [])
      == ["/a/bc/torch/__init__.py"])
for path, want in (("/opt/rocm/lib/libamdhip64.so.7", True), ("/x/torch/lib/librocblas.so", True),
                   ("/x/torch/lib/libhipblaslt.so", True), ("/x/torch/lib/libtorch_hip.so", True),
                   ("/usr/lib/libm.so.6", False), ("/opt/rocm/lib/notes.txt", False)):
    check(f"library pattern: {path} {want}", bool(R.LIBRARIES.search(path)) == want)

print(f"{len(FAILS)} failed" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
