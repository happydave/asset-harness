#!/usr/bin/env python3
"""Tests for decode_rows.py's summary, CPU only, plain `python3 test_decode_rows.py`. Needs torch, for the lines' real form."""
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import decode_rows as D  # noqa: E402
import repro_gemm_sites as R  # noqa: E402

with torch.inference_mode(), R.Products() as products:
    for rows in (5, 9, 7):
        torch.nn.functional.linear(torch.rand(rows, 3), torch.rand(2, 3), torch.rand(2))
    torch.rand(11, 4) @ torch.rand(4, 6)
    torch.bmm(torch.rand(2, 8, 4), torch.rand(2, 4, 4))
    torch.nn.functional.conv2d(torch.rand(1, 2, 4, 4), torch.rand(1, 2, 1, 1))
got = D.by_shape(products.seen)
good = got == ({("addmm", 3, 2): (3, 9), ("mm", 4, 6): (1, 11)}, {"bmm 2x8x4 @ 2x4x4": 1})
print("all passed" if good else f"FAIL the calls and the most rows of each shape, with a bias and without {got} {products.seen}")
sys.exit(0 if good else 1)
