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

measured = R.measure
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
