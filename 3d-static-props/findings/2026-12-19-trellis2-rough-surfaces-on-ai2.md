# Findings: why `ai2`'s TRELLIS.2 meshes were rougher than `gtr`'s

**Date:** 2026-12-19 · **Work item:** WI 3278 (tickets) · **Host:** `ai2`, R9700 (gfx1201), kernels 7.0.0-42 and -44 ·
**Image:** `localhost/wi1600-comfyui:0.37.2` (`64364b38b3e7`), torch 2.10.0+rocm7.2.4 ·
**Checkout:** ComfyUI v0.37.2 (`830232b8`) ·
**Evidence:** tickets `docs/pending/3278-ah-trellis2-rough-surfaces-on-ai2/investigate.md`

## Verdicts

- **The decimation made them rough, through one wrong product.** `DecimateMesh` prices every edge collapse with one batched
  matrix product. On this card a single-precision batched product of more than 65,536 matrices writes the first 65,536
  results and leaves the rest as the memory held them, with no error. In the round that was checked, 9,915,822 of 10,000,000
  costs were off by more than 10 %.
- **`rocm_bmm_guard` corrects it.** It makes that product in runs of at most 65,536. `ai2`'s crate from the shipped seeds went
  from 0.571-0.983 % to 0.230 and 0.237 %, and its chair from 0.615 % to 0.088 %, twice.
- **What is left depends on the sample.** Those two are still just above `gtr`'s ranges. Other samples made on `ai2` are within
  or below them, and a crate sampled on `gtr` is as rough as `ai2`'s once finished on `ai2`.

## The numbers

Share of edge length where the surface turns by more than 120° (`mesh_folds.py`), about 700,000 triangles. Each sample was
finished twice, except `gtr`'s, which are separate runs.

| Mesh | Sampled on | Finished on | over 120° |
|---|---|---|---|
| crate, shipped seeds, no guard | `ai2` | `ai2` | 0.571 to 0.983 % |
| crate, shipped seeds | `ai2` | `ai2`, guard | 0.230, 0.237 % |
| crate, noise changed by a thousandth, 1 | `ai2` | `ai2` | 0.137, 0.140 % |
| the same, 2 | `ai2` | `ai2`, guard | 0.259, 0.238 % |
| the same, 3 | `ai2` | `ai2`, guard | 0.080, 0.080 % |
| the same, 4 | `ai2` | `ai2` | 0.111, 0.106 % |
| crate, shipped seeds | `gtr` | `ai2` | 0.268, 0.256 % |
| crate, six runs, three raw vertex counts | `gtr` | `gtr` | 0.102 to 0.168 % |
| chair, shipped seeds, no guard | `ai2` | `ai2` | 0.615 % |
| chair, shipped seeds | `ai2` | `ai2`, guard | 0.088, 0.088 % |
| chair, shipped seeds | `ai2`'s CPU | `ai2`, guard | 0.042, 0.043 % |
| chair, two runs | `gtr` | `gtr` | 0.083, 0.086 % |

Corrected rows without "guard" used an elementwise sum in its place. On the three meshes finished both ways the two agreed within
0.02 points.

`gtr`'s crates say the same about samples: runs with one raw vertex count score within 0.012 points of each other, and the
three counts score 0.10, 0.14 and 0.16 %.

![`ai2` with the guard on the left, `gtr` on the right](samples-2026-12-19/ai2_guarded_beside_gtr.jpg)

## Recommendation

Make an asset that will be kept from two or three seeds, on either host. Score each beside the others, read the open-edge count,
look at it close up without its texture, and choose. The owner decides whether kept assets may be made on `ai2`.

**Keep `RemeshMesh`'s `qef` off and `DecimateMesh` at `midpoint` on `ai2`.** The other settings also call a batched solve, which
raised a HIP error above 65,536 matrices there (seen once). The guard does not cover it.

## What these runs do not show

- **Whether `gtr`'s own remesh and decimation make a smoother mesh** from the same sample. They were not given one of `ai2`'s.
- **Whether `gtr` has the wrong product too.** Not tested then. WI 3363 tested it on 2026-12-20: it does not
  ([the batched-product finding](2026-12-19-batched-products-in-ai2-lanes.md)).
- **What makes one sample smoother than another.** It does not follow the raw vertex count.
- **That the sampling on `ai2` is right throughout.** The model calls that were compared with 32-bit ones on the CPU were as close
  as the CPU's own rounding. The steps between them were not compared.
- **How often a crate comes out rough.** Five samples from `ai2` and three or four from `gtr` are too few for a rate.

## Also learned

- **A good fold score can hide pinholes.** The chair from the shipped seeds shows three, with 227 and 235 open edges against 4 and
  0 on `gtr`'s two. They are there before the decimation. The chair sampled on the CPU has none.
- **The same seeds do not give the same object on both hosts.** One graph, one image and one set of models gave 44,586 tokens
  on `ai2` and 44,938 on `gtr`.
