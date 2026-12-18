#!/usr/bin/env python3
"""Tests for the ROCm batched-product guard, CPU only, plain `python3 test_rocm_bmm_guard.py`, no pytest. Needs torch.

The split is checked through a recording einsum, the values through torch's own einsum on the CPU against
elementwise sums. Whether the card gets the products right is test_rocm_bmm_guard_live.py's question.
"""
import importlib
import logging
import os
import sys
import types
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["ROCM_BMM_GUARD"] = "0"  # the import installs nothing; install() is called explicitly below
import rocm_bmm_guard as G  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


class Recorder:
    """An einsum that records each call's operand sizes and returns one zero per leading row."""
    def __init__(self):
        self.calls = []

    def __call__(self, form, *operands):
        self.calls.append((form, operands))
        first = operands[0][0] if isinstance(operands[0], (list, tuple)) else operands[0]
        return torch.zeros(first.shape[0] if first.dim() else 1)

    def sizes(self):
        return [ops[0].shape[0] for _, ops in self.calls]


def edge_cost(v, q):
    return ((v.unsqueeze(2) * q).sum(1) * v).sum(1)


def splits():
    print("the split")
    for batch, want in ((65535, [65535]), (65536, [65536]), (65537, [65536, 1]),
                        (1_048_577, [65536] * 16 + [1])):
        rec = Recorder()
        v, q = torch.empty(batch, 4), torch.empty(batch, 4, 4)
        out = G.split_einsum(rec)("ei,eij,ej->e", v, q, v)
        check(f"{batch}: calls of {sorted(set(want))} x {len(want)}", rec.sizes() == want, rec.sizes()[:3])
        check(f"{batch}: one result per row", out.shape == (batch,), out.shape)


def values():
    print("the values, joined in order")
    gen = torch.Generator().manual_seed(3278)
    guarded = G.split_einsum(torch.einsum)

    def near(got, want):
        return got.shape == want.shape and torch.allclose(got, want, rtol=0, atol=1e-4)
    for batch in (65537, 1_048_577):
        v, q = torch.randn(batch, 4, generator=gen), torch.randn(batch, 4, 4, generator=gen)
        check(f"ei,eij,ej->e at {batch}", near(guarded("ei,eij,ej->e", v, q, v), edge_cost(v, q)))
        n, p = torch.randn(batch, 12, 3, generator=gen), torch.randn(batch, 12, generator=gen)
        check(f"vec,ved->vcd at {batch}", near(guarded("vec,ved->vcd", n, n), (n.unsqueeze(3) * n.unsqueeze(2)).sum(1)))
        check(f"ve,vec->vc at {batch}", near(guarded("ve,vec->vc", p, n), (p.unsqueeze(2) * n).sum(1)))


def passes_through():
    print("calls left alone")
    big = 70_000
    a, m = torch.empty(big, 4), torch.empty(big, 4, 4)
    cases = {
        "an outer product": ("fi,fj->fij", (a, a)),
        "a form without ->": ("ei,eij", (a, m)),
        "a leading index missing from an operand": ("ei,ij->e", (a, torch.empty(4, 4))),
        "the leading index not first in the output": ("ei,eij->je", (a, m)),
        "operands given as one list": ("ei,eij->ej", ([a, m],)),
        "an operand that is not a tensor": ("ei,eij->ej", (a, m.numpy())),
        "a form with ...": ("...i,...ij->...j", (a, m)),
        "first dimensions of different sizes": ("ei,eij->ej", (torch.empty(1, 4), m)),
        "a batch of 65,536": ("ei,eij->ej", (a[:65536], m[:65536])),
    }
    for name, (form, ops) in cases.items():
        rec = Recorder()
        G.split_einsum(rec)(form, *ops)
        same = len(rec.calls) == 1 and rec.calls[0][0] == form and len(rec.calls[0][1]) == len(ops) \
            and all(x is y for x, y in zip(rec.calls[0][1], ops))
        seen = [(f, [getattr(o, "shape", o) for o in os_]) for f, os_ in rec.calls]
        check(f"{name}: one call, unchanged", same, seen)


def installs():
    print("install and switches")
    q, r = types.SimpleNamespace(torch=torch), types.SimpleNamespace(torch=torch)
    found = {"pkg.qem": q, "pkg.remesh": r}
    importer = found.__getitem__
    done = G.install(("pkg.qem", "pkg.remesh"), importer)
    check("both modules guarded", done == {"pkg.qem": True, "pkg.remesh": True}, done)
    original = getattr(q.torch.einsum, "rocm_bmm_guard_original", None)
    check("the module's einsum is the guard's", original is torch.einsum)
    check("other names are torch's own", q.torch.Tensor is torch.Tensor and q.torch.cat is torch.cat
          and q.torch.linalg is torch.linalg)
    check("torch.einsum itself is unchanged", not hasattr(torch.einsum, "rocm_bmm_guard_original"))
    layer = q.torch
    G.install(("pkg.qem",), importer)
    check("a second install leaves one layer", q.torch is layer)

    def missing(name):
        if name == "pkg.gone":
            raise ImportError("No module named 'pkg.gone'")
        return found[name]
    found["pkg.bare"] = types.SimpleNamespace()
    fresh = types.SimpleNamespace(torch=torch)
    found["pkg.fresh"] = fresh
    warned = []
    G._log.warning = lambda message, *args: warned.append(message % args)
    try:
        done = G.install(("pkg.gone", "pkg.bare", "pkg.fresh"), missing)
    finally:
        del G._log.warning
    check("a module that cannot be imported: False", done["pkg.gone"] is False, done)
    check("a module without torch: False", done["pkg.bare"] is False, done)
    check("one warning for each", len(warned) == 2 and "pkg.gone" in warned[0] and "pkg.bare" in warned[1], warned)
    check("the other module is still guarded", done["pkg.fresh"] is True and fresh.torch is not torch, done)

    hip = torch.version.hip
    try:
        for flag, build, want in (("0", "7.2", False), ("1", None, True), (None, "7.2", True), (None, None, False)):
            if flag is None:
                os.environ.pop("ROCM_BMM_GUARD", None)
            else:
                os.environ["ROCM_BMM_GUARD"] = flag
            torch.version.hip = build
            kind = "HIP" if build else "non-HIP"
            check(f"ROCM_BMM_GUARD={flag} on a {kind} build: wanted {want}", G.wanted() is want)
    finally:
        torch.version.hip = hip
        os.environ["ROCM_BMM_GUARD"] = "0"


def at_import():
    """What importing the package does, with stand-ins under the real module names."""
    print("at import")
    global G
    saved = {name: sys.modules.get(name) for name in G.MODULES}
    stubs = {name: types.ModuleType(name) for name in G.MODULES}
    warned = []

    class Warnings(logging.Handler):
        def emit(self, record):
            if record.levelno >= logging.WARNING:
                warned.append(record.getMessage())
    handler = Warnings()
    G._log.addHandler(handler)
    try:
        for stub in stubs.values():
            stub.torch = torch
        sys.modules.update(stubs)
        os.environ["ROCM_BMM_GUARD"] = "0"
        G = importlib.reload(G)
        check("ROCM_BMM_GUARD=0: each module keeps torch itself", all(s.torch is torch for s in stubs.values()))
        os.environ["ROCM_BMM_GUARD"] = "1"
        G = importlib.reload(G)
        check("ROCM_BMM_GUARD=1: each module is guarded",
              all(getattr(s.torch, "rocm_bmm_guard", None) for s in stubs.values()))
        sys.modules.update({name: None for name in G.MODULES})
        warned.clear()
        G = importlib.reload(G)
        check("wanted, with neither module importable: a warning says so",
              any("no module could be guarded" in line for line in warned), warned)
    finally:
        G._log.removeHandler(handler)
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        os.environ["ROCM_BMM_GUARD"] = "0"
        G = importlib.reload(G)


def main():
    print("rocm_bmm_guard")
    splits()
    values()
    passes_through()
    installs()
    at_import()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
