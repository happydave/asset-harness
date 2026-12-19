#!/usr/bin/env python3
"""Where torch.bmm goes wrong on a GPU, by precision, shape and batch (WI 3284). Needs torch and no other file.

    repro_batched.py [--site-packages DIR] [--check]

Each cell is one batch of random matrices, multiplied twice on the GPU: plainly, and into a buffer filled with 0.5. The
operands are small integers, so every result is exact in every precision, no result is 0.5, and a result is wrong when
any element differs from the CPU's fp64 product. A plain result left unwritten can equal the right one by chance, so the
plain count is a lower bound; the filled one is not. "index" is a place in the batch, counted from 0.

--site-packages DIR runs on the torch in DIR instead. The script starts itself again for that, because the loader reads
LD_LIBRARY_PATH only at start, and stops unless torch and each BLAS and HIP library loaded with it come from DIR. One loaded
later, by the first product, is printed and not tested. --check stops after that test, before any product, and needs no GPU.

The largest cell holds three fp64 arrays of 4 GiB on the GPU.
"""
import os
import re
import sys

import torch

PRECISIONS = (torch.float16, torch.bfloat16, torch.float32, torch.float64)
# rows, inner, columns
SHAPES = ((1, 4, 1), (1, 4, 4), (3, 3, 1), (3, 3, 3), (4, 4, 4), (1, 16, 16), (1, 32, 32), (1, 64, 64), (64, 64, 64),
          (1, 64, 81), (1, 81, 64))
BATCHES = (65535, 65536, 65537, 131072, 200_000, 1_048_577)
MOST_ELEMENTS = 1 << 29
FILL = 0.5
LIBRARIES = re.compile(r"/lib(amdhip64|hip|roc|torch_hip|hsa)[^/]*\.so[^/]*$")


def say(*parts):
    print(*parts, sep="\t", flush=True)


def name(dtype):
    return str(dtype).removeprefix("torch.")


def cells():
    """Each shape and batch, and whether it runs: no operand or result may pass MOST_ELEMENTS."""
    for m, k, n in SHAPES:
        for batch in BATCHES:
            yield (m, k, n), batch, batch * max(m * k, k * n, m * n) <= MOST_ELEMENTS


def operands(shape, batch, generator):
    """Integers whose products sum to at most 256, which bfloat16 still holds exactly."""
    m, k, n = shape
    low, high = (1, 2) if k <= 64 else (0, 1)
    return (torch.randint(1, 3, (batch, m, k), generator=generator, dtype=torch.int8),
            torch.randint(low, high + 1, (batch, k, n), generator=generator, dtype=torch.int8))


def judge(got, want):
    """Wrong results, the first wrong index, the last right index, and the results that still hold the fill."""
    got = got.cpu().double()
    wrong = (got != want).flatten(1).any(1)
    bad, good = wrong.nonzero().flatten(), (~wrong).nonzero().flatten()
    return (len(bad), int(bad[0]) if len(bad) else "-", int(good[-1]) if len(good) else "-",
            int((got == FILL).flatten(1).all(1).sum()))


def measure(a, b, want, dtype, device, bmm=torch.bmm):
    x, y = a.to(dtype).to(device), b.to(dtype).to(device)
    plain = judge(bmm(x, y), want)[:3]
    out = torch.full(want.shape, FILL, dtype=dtype, device=device)
    place = out.data_ptr()
    bmm(x, y, out=out)
    if out.data_ptr() != place:
        sys.exit("bmm moved the result buffer")
    return plain + judge(out, want)


def table(device, bmm=torch.bmm, after_first=lambda: None):
    say("precision", "rows x inner x columns", "batch", "plain: wrong", "first wrong index", "last right index",
        "filled: wrong", "first wrong index", "last right index", "still the fill")
    generator = torch.Generator().manual_seed(3284)
    found = {}
    for shape, batch, runs in cells():
        label = " x ".join(map(str, shape))
        if not runs:
            for dtype in PRECISIONS:
                say(name(dtype), label, batch, "skipped for size")
            continue
        a, b = operands(shape, batch, generator)
        want = torch.bmm(a.double(), b.double())
        for dtype in PRECISIONS:
            row = measure(a, b, want, dtype, device, bmm)
            say(name(dtype), label, batch, *row)
            found.setdefault((name(dtype), label), []).append((batch, row))
            after_first()
            after_first = lambda: None
    say("summary", "rows x inner x columns", "largest batch with no wrong result", "smallest batch with one",
        "first wrong indexes")
    for (precision, label), rows in sorted(found.items()):
        right = [batch for batch, row in rows if not row[0] and not row[3]]
        wrong = [(batch, {row[1], row[4]} - {"-"}) for batch, row in rows if row[0] or row[3]]
        say(precision, label, max(right, default="-"), min((batch for batch, _ in wrong), default="-"),
            *sorted(set().union(*(first for _, first in wrong))))


def loaded():
    with open("/proc/self/maps") as maps:
        paths = {line.split(None, 5)[5].strip() for line in maps if line.count("/")}
    return sorted(path for path in paths if LIBRARIES.search(path))


def outside(folder, torch_file, libraries):
    """What does not come from `folder`. Links are followed on both sides."""
    root = os.path.realpath(folder) + os.sep
    return [path for path in (torch_file, *libraries) if not os.path.realpath(path).startswith(root)]


def restart(folder):
    env = {key: value for key, value in os.environ.items() if key != "LD_LIBRARY_PATH"}
    env.update(PYTHONPATH=folder, REPRO_BATCHED_STARTED="1")
    os.execve(sys.executable, [sys.executable, os.path.abspath(__file__), *sys.argv[1:]], env)


def main():
    args = sys.argv[1:]
    folder = args[args.index("--site-packages") + 1] if "--site-packages" in args else None
    if folder and "REPRO_BATCHED_STARTED" not in os.environ:
        restart(folder)
    say("torch", torch.__version__, "hip", torch.version.hip, "from", os.path.dirname(torch.__file__))
    libraries = loaded()
    for path in libraries:
        say("loaded", path)
    if folder:
        strays = outside(folder, torch.__file__, libraries)
        if strays or not libraries:
            sys.exit(f"not all from {folder}: {strays or 'no HIP or BLAS library is loaded'}")
    if "--check" in args:
        return
    say("device", torch.cuda.get_device_name(0))
    table("cuda", after_first=lambda: [say("loaded by the first product", path)
                                       for path in loaded() if path not in libraries])


if __name__ == "__main__":
    main()
