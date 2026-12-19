#!/usr/bin/env python3
"""Tests for the ROCm GEMM guard, CPU only, plain `python3 test_rocm_gemm_guard.py`, no pytest.

The guard's job is row batching and nothing else: chunked output must equal the unchunked output
to float rounding (a remainder chunk takes a different BLAS kernel), chunk boundaries must fall on multiples of the chunk, and
a small input must not be chunked. The forward is exercised through a fake sparse tensor with the `.feats`/`.replace` shape the
decoder's tensors have, and through a plain tensor.
"""
import importlib
import os
import sys
import types
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["ROCM_GEMM_GUARD"] = "1"          # force active on this CPU host
import rocm_gemm_guard as G  # noqa: E402

LIMIT = 524_288  # written out, so that a changed CHUNK fails here
WIDE = 2_097_152  # the same for WIDE_CHUNK
FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


class Sparse:
    """The two members the guard relies on, as comfy.ldm.trellis2.vae's SparseTensor has them."""
    def __init__(self, feats):
        self.feats = feats

    def replace(self, feats):
        return Sparse(feats)


def make_linear(calls):
    """A deterministic fp32 Linear whose forward records the row count of every call."""
    torch.manual_seed(1)
    lin = torch.nn.Linear(16, 8)

    def forward(inp):
        feats = inp.feats if hasattr(inp, "feats") else inp
        calls.append(feats.shape[0])
        out = torch.nn.functional.linear(feats, lin.weight, lin.bias)
        return inp.replace(out) if hasattr(inp, "feats") else out
    lin.forward = forward
    return lin


class Block(torch.nn.Module):
    """The part of SparseConvNeXtBlock3d the guard relies on, its two layers recording the rows and precision of each call."""
    def __init__(self, channels):
        super().__init__()
        torch.manual_seed(2)
        self.mlp = torch.nn.Sequential(torch.nn.Linear(channels, 4 * channels), torch.nn.SiLU(inplace=True),
                                       torch.nn.Linear(4 * channels, channels))
        self.calls = []
        for layer in (self.mlp[0], self.mlp[2]):
            layer.forward = lambda x, layer=layer: (self.calls.append((layer.in_features, x.shape[0], x.dtype)),
                                                    torch.nn.functional.linear(x, layer.weight.to(x.dtype), layer.bias.to(x.dtype)))[1]


def test_blocks():
    """The ConvNeXt blocks: fp32 in chunks of 2^19 rows, any other precision in chunks of 2^21."""
    linear = lambda *a, **k: make_linear([])  # noqa: E731
    vae = types.SimpleNamespace(SparseLinear=linear, SparseConvNeXtBlock3d=Block)
    check("install guards both", G.install(vae) and vae.SparseConvNeXtBlock3d is not Block and vae.SparseLinear is not linear)
    check("the guarded block's factory names both chunks", getattr(vae.SparseConvNeXtBlock3d, "rocm_gemm_guard", None) == (LIMIT, WIDE))
    first = vae.SparseConvNeXtBlock3d, vae.SparseLinear
    check("a second install changes neither", G.install(vae) and first == (vae.SparseConvNeXtBlock3d, vae.SparseLinear))
    guarded, plain = vae.SparseConvNeXtBlock3d(2), Block(2)
    check("a block's state-dict keys are unchanged", list(guarded.state_dict()) == list(plain.state_dict()))
    for dtype in (torch.float32, torch.float16, torch.bfloat16):
        size = LIMIT if dtype == torch.float32 else WIDE
        for rows in (size, size + 1, *((3 * size + 5,) if dtype == torch.float32 else (LIMIT + 1, 1_577_827, 4_194_305))):
            x = torch.randn(rows, 2, dtype=dtype)
            guarded.calls.clear(), plain.calls.clear()
            with torch.no_grad():
                out, want = guarded.mlp(x.clone()), plain.mlp(x.clone())
            pieces = [min(size, rows - s) for s in range(0, rows, size)]
            right = guarded.calls == [(k, p, dtype) for p in pieces for k in (2, 8)] and out.dtype == dtype and (
                torch.equal(out, want) if len(pieces) == 1 else (out - want).abs().max() <= (1e-5 if dtype == torch.float32 else 2e-2))
            check(f"a block's mlp, {rows} rows of {dtype}: calls of {pieces}", right, guarded.calls)
    without = types.SimpleNamespace(SparseLinear=linear)
    heard = []
    G._log.warning = lambda text, *_: heard.append(text)
    check("without the block's class: a warning, and SparseLinear still guarded",
          G.install(without) and without.SparseLinear is not linear and len(heard) == 1, heard)
    bare = types.SimpleNamespace(SparseLinear=linear, SparseConvNeXtBlock3d=lambda channels: torch.nn.Identity())
    check("a block without an mlp: a warning, and SparseLinear still guarded", G.install(bare) and bare.SparseLinear is not linear
          and isinstance(bare.SparseConvNeXtBlock3d(2), torch.nn.Identity) and len(heard) == 2, heard)
    del G._log.warning


def main():
    print("rocm_gemm_guard")
    check("guard reports wanted() under ROCM_GEMM_GUARD=1", G.wanted() is True)

    # install() against a fake vae module
    calls = []
    fake_vae = types.SimpleNamespace(SparseLinear=lambda *a, **k: make_linear(calls))
    check("install replaces SparseLinear", G.install(fake_vae) and fake_vae.SparseLinear is not None)
    factory = fake_vae.SparseLinear
    check("the guarded factory names its chunk", getattr(fake_vae.SparseLinear, "rocm_gemm_guard", None) == LIMIT)
    check("install is idempotent", G.install(fake_vae) and fake_vae.SparseLinear is factory)

    for rows in (LIMIT - 1, LIMIT, LIMIT + 1, 2 * LIMIT, 6 * LIMIT + 7):
        calls.clear()
        module = factory()
        x = torch.randn(rows, 16)
        ref = torch.nn.functional.linear(x, module.weight, module.bias)
        out = module.forward(Sparse(x))
        # A tolerance, not bitwise: a one-row remainder takes a different CPU BLAS kernel than the
        # big GEMM and rounds differently in the last bit; the guard changes batching, not values.
        dev = (out.feats - ref).abs().max().item()
        check(f"{rows} rows (sparse): chunked == unchunked within 1e-5", dev <= 1e-5, f"max|dev|={dev}")
        expected_calls = [min(LIMIT, rows - s) for s in range(0, rows, LIMIT)]
        check(f"{rows} rows: GEMM row counts {expected_calls[:2]}…", calls == expected_calls, calls[:4])
        check(f"{rows} rows: no call above 2^19", max(calls) <= LIMIT, max(calls))
        calls.clear()
        out2 = module.forward(x)
        dev2 = (out2 - ref).abs().max().item()
        check(f"{rows} rows (plain tensor): chunked == unchunked within 1e-5", dev2 <= 1e-5, f"max|dev|={dev2}")

    # off switch: the original forward is called once with everything
    os.environ["ROCM_GEMM_GUARD"] = "0"
    check("guard reports not wanted() under ROCM_GEMM_GUARD=0", G.wanted() is False)
    calls.clear()
    plain = make_linear(calls)
    x = torch.randn(LIMIT + 5, 16)
    plain.forward(Sparse(x))
    check("unguarded module makes one call with all rows", calls == [LIMIT + 5], calls)

    test_blocks()

    # a vae module without SparseLinear: nothing installed, no exception
    check("install on a module without SparseLinear returns False", G.install(types.SimpleNamespace()) is False)

    heard = []
    os.environ["ROCM_GEMM_GUARD"] = "1"
    G._log.warning = lambda text, *values: heard.append(text % values)
    importlib.reload(G)
    check("loaded where the decoder cannot be imported: a warning", len(heard) == 1 and "cannot import" in heard[0], heard)

    print()
    if FAILS:
        print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}"); return 1
    print("all checks passed"); return 0


if __name__ == "__main__":
    sys.exit(main())
