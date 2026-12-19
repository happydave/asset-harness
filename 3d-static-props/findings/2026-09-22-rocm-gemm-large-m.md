# The TRELLIS.2 NaN is a ROCm GEMM defect for M > 2^20 rows with a small N

**WI 1613** · 2026-09-22 · ai2 (R9700, gfx1201, torch `2.10.0+rocm7.2.4`, HIP 7.2.53211) ·
follows [2026-09-19's WI 1600 findings](../../../../tickets/docs/pending/1600-ah-spike-trellis2-comfyui-core-rocm/spike.md)

> **Corrected 2026-12-19, WI 3334: this rule is for fp16 and bf16 at narrow outputs. In fp32 the limit is lower and width does not
> save it.** The text below stands as it was written, from fp16 runs and one fp32 length. Measured since, on both torch builds on
> `ai2`:
> - **fp32:** wrong from row **524,288 (2^19)** at each output width run from 1 to 64, and at 32 to 1024 and 128 to 512. Right at 524,288 rows.
> - **fp16 and bf16:** wrong from row 1,048,576 (2^20) at narrow outputs, as below. One wide layer, 512 to 128, was right at 3,145,729 rows and
>   wrong in its last row at 4,194,305.
> - The rows past the limit are **not written**: they hold what the memory held, which is why results differed between runs.
> - The workaround and the guard now use chunks of **2^19** rows, and the guard covers the decoder's wide layers too.
>
> Tables, lanes and what was not tested: [the findings of 2026-12-19](2026-12-19-large-products-in-ai2-lanes.md).

## The finding

`torch.nn.functional.linear(x, w)` on this stack returns wrong, run-to-run non-deterministic
results when `x` has **more than 2^20 rows** and `w` has **16 or fewer output features**. Random
data, no model:

| M (rows) | N | wrong outputs (|dev| > 1 vs CPU fp32) |
|---|---|---|
| 1,048,576 | 8 | 0 |
| 1,048,577 | 8 | 8 |
| 1,577,827 | 8 | 4,171,838 (a third) |
| 1,577,827 | 16 | 8,338,470 |
| 1,577,827 | 64 / 128 | 0 / 0 |

K (64, 128, 256) does not matter; fp16, bf16 and fp32 are all affected (fp32 max deviation ~330).
The same call is correct and deterministic on an RTX 5070 and on the CPU.

The TRELLIS.2 shape decoder's per-voxel subdivision heads are `Linear(C, 8)` over every voxel of a
stage; above a million voxels (the 1024-and-up cascade; not the 512 decode) they hit this shape. At
fp16 the wrong values overflow to inf and become the NaN vertices WI 1600 saw; at fp32 the mesh is
finite and silently wrong (a different vertex count on every run). **Every ROCm decode of the test
latent was wrong, the NaN-free ones included.** The CUDA and CPU decodes agree with each other.

## The workaround

Apply every decoder `Linear` in chunks of at most 2^20 rows (`workaround_chunked_linear.py`):
the reference mesh comes back (6,481,922 vertices, 0 NaN, identical on four runs), and the decode
is faster (2 s against 5.5–9.7 s on the broken path). **Carried into the lane by WI 1741** as the
`prototypes/trellis2-comfyui/rocm_gemm_guard/` custom-node package (install into the mounted
checkout's `custom_nodes/`; active on HIP builds; `ROCM_GEMM_GUARD=0` off, `=1` forces on); its
live gate decodes a saved latent twice and requires the reference count. The upstream report is
WI 1743 (the owner files or approves the filing).
*2026-09-23, WI 1745:*
- The defect is absent on gfx1151 (`gtr`, same image). `repro_synthetic.py` is clean in both BLAS
  arms, and hipBLASLt serves every call there.
- The reference count is exact only per device: `gtr`'s GPU gives 6,481,890 and its CPU 6,482,059,
  against 6,481,922 on `ai` and `ai2`. The live gate now allows 1e-4 of the reference.

*2026-12-16, WI 1767:* the defect and the guard are unchanged on ComfyUI v0.37.2 on `ai2`: 22 of 22
unguarded decodes wrong, 8 of 8 guarded ones right
([findings](2026-12-16-comfyui-v0372-on-ai2.md)).

## Scripts

All in `prototypes/trellis2-comfyui/`: `run_trellis2_decode.py`, `trellis2_latent_io.py` +
`wi1613_latent_io/`, `bisect_decode.py`, `repro_linear.py`, `repro_synthetic.py`,
`workaround_chunked_linear.py`. Evidence and the full trail: the WI 1613 spike record in tickets.

## Caution for the rest of the estate's ROCm work

Any per-row head with a small output width over more than a million rows — sparse-voxel decoders,
point-cloud heads, per-token classifiers — is exposed on this toolchain until it is fixed.
