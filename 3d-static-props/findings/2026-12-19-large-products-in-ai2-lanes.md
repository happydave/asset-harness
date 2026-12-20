# Findings: very long matrix products in the lanes that run on `ai2`

**Date:** 2026-12-19 · **Work item:** WI 3334 (tickets) · **Host:** `ai2`, R9700 (gfx1201), kernel 7.0.0-44 ·
**Builds:** torch 2.10.0+rocm7.2.4 in the images, 2.10.0+rocm7.0 in `/opt/comfyui-env` ·
**Evidence:** tickets `docs/pending/3334-ah-ai2-gemm-defect-unguarded-sites/evidence/`; for `gtr`, `docs/pending/3363-ah-gtr-matrix-fault-test/evidence/`

2^19 is 524,288 and 2^20 is 1,048,576. A "row" is one step along a product's long side.

## Verdicts

- **In fp32 this card gets a product of more than 524,288 rows wrong**, at each output width run from 1 to 64 and at three of six wider layers; at
  the other three the limit is 1,048,576. It leaves the rows past the limit as the memory held them, with no error. In fp16 and bf16 the limit
  is 1,048,576 at 8 outputs, and one wide layer, 512 to 128, was wrong in its last row at 4,194,305, in both of two runs. Both torch builds do it in fp32 and at 8 outputs; the wide layers were
  run on the images' build only.
- **The three sites the work item named are all wrong past 524,288 rows.** One damaged output we had made: the MoGe reliefs of June.
- **Two guards, two refusals.** `rocm_gemm_guard` now uses chunks of 524,288 rows, and covers the decoder's wide layers too. `rocm_proj_guard` is new, for Pixal3D.
  `run_moge.py` refuses an image above 524,288 pixels, and the clip scripts refuse four samplers.
- **`gtr` (gfx1151) does not have this fault** (WI 3363, 2026-12-20). Every product, site and convolution below was right there, on both of its torch
  builds, to the longest length run. Its lanes need no guard for long products; the TRELLIS.2 lane keeps `rocm_gemm_guard`, which changes nothing there.
- **No lane runs a model in fp32 unless told to**, so no model's own layers pass the fp32 limit by default.

## The limit, measured

`prototypes/trellis2-comfyui/repro_gemm_sites.py`. Each call was made twice, with free memory filled with NaN first, and compared with
an fp64 result from the CPU.

<!-- limits: check_3334.py -->
| Precision | Inner size to output width | Right up to | Wrong from | First wrong row | Longest run |
|---|---|---|---|---|---|
| fp32 | 64 to 8; 128 to 512; 64 to 17; 64 to 24; 64 to 32; 64 to 48; 64 to 64; 128 to 64 | 524,288 | 524,289 | 524,288 | 1,577,827 |
| fp32 | 64 to 6; 64 to 7; 128 to 8; 256 to 8; 64 to 9; 64 to 12; 64 to 16; 32 to 1024 | 524,288 | 524,289 | 524,288 | 1,048,576 |
| fp32 | 512 to 128; 128 to 128 | 1,048,576 | 1,048,577 | 1,048,576 | 1,577,827 |
| fp32 | 3, 4 and 64 to 1 through 64 | 524,288 | 524,289 | 524,288 | 2,097,153 to 13,205,794 |
| fp32 | 256 to 1024 | 524,288 | 524,289 | 524,288 or 1,048,576 | 1,048,577 |
| fp32 | 1024 to 256 | 1,048,576 | 1,048,577 | 1,048,576 | 1,048,577 |
| fp32 | 3, 4 and 64 to 1 through 64, turned round: few rows by many columns | the longest run | none | none | 2,097,153 to 13,205,794 |
| fp16 and bf16 | 64 to 8 | 1,048,576 | 1,048,577 | 1,048,576 | 1,577,827 |
| fp16 and bf16 | 512 to 128 | 3,145,729 | 4,194,305 | 4,194,304 | 4,194,305 |
| fp16 and bf16 | 64 to 6; 64 to 7; 128 to 8; 256 to 8; 64 to 9; 64 to 12; 64 to 16; 32 to 1024 | 1,048,576 | none | none | 1,048,576 |
| fp16 and bf16 | 64 to 17; 64 to 24; 64 to 32; 64 to 48; 64 to 64; 128 to 64; 128 to 128 | 1,577,827 | none | none | 1,577,827 |
| fp16 and bf16 | 256 to 1024; 1024 to 256 | 2,097,153 | none | none | 2,097,153 |
| fp16 and bf16 | 128 to 512 | 4,194,305 | none | none | 4,194,305 |
| fp64 | 3 to 3 | 1,048,576 | 1,048,577 | 1,048,576 | 13,205,794 |
| fp64 | 3 to 3, turned round: few rows by many columns | 13,205,794 | none | none | 13,205,794 |
<!-- end of limits -->

**On `gtr`** (Radeon 8060S, gfx1151; WI 3363, 2026-12-20) the same probe ran twice on each of two builds: torch 2.10.0+rocm7.2.4, in the TRELLIS.2 lane's
image with v0.37.2's ComfyUI, and 2.13.0+rocm10.0.0, in the ComfyUI service's image with its v0.46.3. Each run went part by part (`--parts`). No call was
wrong in any of them, and the two builds reached the same lengths:

| Precision | Inner size to output width | Wrong from | Longest run |
|---|---|---|---|
| fp32 | 64 to 6, 7, 9, 12, 16; 128 to 8; 256 to 8; 32 to 1024 | none | 1,048,576 |
| fp32 | 64 to 8, 17, 24, 32, 48, 64; 128 to 64, 128, 512; 512 to 128 | none | 1,577,827 |
| fp32 | 256 to 1024; 1024 to 256 | none | 1,048,577 |
| fp32 | 3, 4 and 64 to 1 through 64, both ways round | none | 2,097,153 to 13,205,794 |
| fp16 and bf16 | 64 to 6, 7, 9, 12, 16; 128 to 8; 256 to 8; 32 to 1024 | none | 1,048,576 |
| fp16 and bf16 | 64 to 8, 17, 24, 32, 48, 64; 128 to 64, 128 | none | 1,577,827 |
| fp16 and bf16 | 256 to 1024; 1024 to 256 | none | 2,097,153 |
| fp16 and bf16 | 128 to 512; 512 to 128 | none | 4,194,305 |
| fp64 | 3 to 3, both ways round | none | 13,205,794 |

The sites below and the convolutions were right there too, at every size in their table. The probe now judges a result in blocks of rows, so that it fits
beside `gtr`'s serving tenants, which share the GPU's memory; the verdicts are the same as before.

**Do not read this as "below 2^20 is safe".** The limit depends on precision and shape, and only the shapes above were tried. Not all of the
wide layers fit one rule: 256 to 1024 in fp32 left every row from 524,288 unwritten at 1,048,576 rows, and only the last row at 1,048,577.

**Convolutions were right**, in fp16 and fp32: 1x1 and 3x3 at 2048 x 2048, width 7 at 2,880,000 samples, and 3x3x3 at 4 x 360 x 640
(fp16 also at 4 x 720 x 1280).

## The sites

| Site, in ComfyUI v0.37.2 | Precision | Right at | Wrong at | Most a lane of ours gives it | What was done |
|---|---|---|---|---|---|
| MoGe, `comfy/ldm/moge/geometry.py` 50 (the same in v0.34.6) | fp32 | 524,288 pixels | 525,312 | 1,048,576, the June reliefs | `run_moge.py` refuses more than 524,288 pixels |
| Pixal3D, `comfy/ldm/trellis2/model.py` 770 and 739 | fp32 | 524,288 voxels | 524,289 | 884,736, the ceiling at target 1536 | `rocm_proj_guard` |
| Pixal3D, the same file, 782 (785 in v0.34.6) | fp32 | 262,144 rows | 531,441 | 4,096: its one caller asks for 16^3 | nothing needed |
| `RenderMesh`, `comfy_extras/nodes_mesh_postprocess.py` 938, 939 | fp32 | 524,288 vertices | 524,289 | none: no graph of ours has the node. One crate's raw mesh would give 13,205,794 | do not add `RenderMesh` with `model_3d_info` to a graph for `ai2` |
| `uni_pc.py` and `sampling.py` (`sa_solver`): `tensordot` | fp32 | 230,400 elements | 2,096,640 | 5,760,000: 97 frames at 1280 x 720 | the clip scripts refuse the four samplers |
| TRELLIS.2 decoder, `SparseLinear` | fp16; fp32 with `--fp32-vae` | 524,288 rows | fp32: 524,289; fp16: 1,048,577 | 14,950,194, at the last head (seen) | `rocm_gemm_guard`, chunk lowered from 2^20 |
| TRELLIS.2 decoder, the ConvNeXt blocks' `mlp`, 128 to 512 and back | the same | fp32: 524,288; fp16: 3,145,729 | fp32: 524,289; fp16: 4,194,305, at 512 to 128 | 3,668,051 (seen) | `rocm_gemm_guard`, now at 524,288 rows in fp32 and 2,097,152 in fp16 and bf16 |

MoGe's real step (`moge_step.py`, the lane's model on June's canyon image) failed the same way at 1024 x 1024 and 1536 x 1536 on both builds,
and was right at 512 x 512. Two and four images in one batch came out right, because `einsum` then turns the product round; nothing relies on it.

**By hand in the ComfyUI service, nothing stops a large MoGe image or those samplers.** Keep MoGe at 524,288 pixels or fewer there too.

## The guards on the card

One saved crate (`crate_1024`) decoded in the container, under the server's memory flags. The fp32 reference is the same decode on the CPU,
on v0.37.2: 6,482,059 vertices, the count WI 1613 had from `gtr`'s CPU. The tolerance is 1 in 10,000.

| Decode | Vertices | Not finite | Verdict |
|---|---|---|---|
| fp16, the guard as it landed | 6,481,929 | 0 | right; 6,481,929 before this item too |
| fp16, no guard | 5,862,893 | 127,595 | wrong |
| fp32, the guard as it landed | 6,482,058 | 0 | right |
| fp32, chunks of 2^19 in the `SparseLinear` heads only | 7,257,345 | 0 | wrong: the ConvNeXt blocks' `mlp` needs the split too |
| fp32, the old guard, chunks of 2^20 | 6,833,292 | 0 | wrong |
| fp32, no guard | 7,931,635 | 0 | wrong |

So `--fp32-vae` is right on `ai2` with this guard, for the shape decoder. The old guard, still in the `~/wi1600` rollback, gets it wrong.

- **The `mlp` split in fp16 and bf16** changes nothing on this crate, whose blocks have 1,577,842 rows. Its own card test
  (`test_rocm_gemm_guard_mlp_live.py`) gives a real block made-up rows: right at 4,194,305 rows in both and at 1,577,827
  in fp32; without the guard, the last row wrong in fp16 and bf16, and every row from 524,288 in fp32.
- **`rocm_proj_guard`** (`test_rocm_proj_guard_live.py`): both call sites right up to 2,097,152 voxels; without it, wrong from voxel 524,288 at 524,289 and above.
- **The largest crates saved from `ai2`**, decoded again in fp16: WI 3278's largest guarded one has 3,668,051 rows at the 128 to 512 level and 14,950,194
  vertices, its plain one 3,271,189 and 13,205,794. Neither passes 4,194,304 rows, and each has the same vertex count with the split and without. Both are
  past 3,145,729, the longest run that was right at 512 to 128, so their last stretch rests on the first wrong row being 4,194,304 and on those equal counts.

## The lanes

"Seen" was recorded or read from a file; "derived" was worked out from the code and the sizes our scripts and records use, with both prompts
joined. The table is the longest product a model or node makes, at any width. Frames and seconds are options of the scripts, so a much longer clip
than any we have made would go further.

| Lane on `ai2` | Longest product | Precision | Verdict |
|---|---|---|---|
| TRELLIS.2, decoder | 3,668,051 rows at a wide layer (seen), and up to 14,950,194 at the last head: its finest level follows the mesh | fp16 | passes the limit at narrow outputs, and could at 512 to 128; **guarded** at both |
| TRELLIS.2, sparse convolution | 155,344 rows a piece in fp16, 77,672 in fp32 (derived) | fp16 | right at these lengths |
| TRELLIS.2 and Pixal3D, flow model | 89,172 tokens for one crate (seen); 1,769,472 at target 1536 (derived ceiling) | bf16, int8 | below the limit as used; see *What this does not show* |
| Pixal3D, projection | 884,736 voxels (derived ceiling) | fp32 | passes the limit; **guarded** |
| MoGe reliefs, `run_moge.py` | one column per pixel: 1,048,576 in June (seen) | fp32 | passed the limit; **refused above 524,288** |
| Mattes (BiRefNet) | 65,536 tokens (derived) | fp16 | below |
| Z-Image and its Fun ControlNet, at 1024 x 1024 or 1280 x 720 | under 10,000 tokens; 16,384 in the VAE's attention (derived) | bf16 | below |
| SDXL, at 768 x 1344 | 8,064 tokens; 16,128 in the VAE's attention (derived) | fp16 | below |
| Qwen-Image-Edit 2511 | under 20,000 tokens, the reference image included (derived) | int8, bf16 | below |
| Wan2.2 i2v: music video, `wan_action` | 180,000 tokens for 97 frames at 1280 x 720 (derived) | fp8, fp16 | below |
| Wan Fun-Control and Wan-Animate-2 at 480 x 832 | 65,520 tokens for 81 frames, and a few thousand for references (derived) | fp8, bf16 | below |
| the same four lanes' samplers | 5,760,000 latent elements (derived) | fp32 | `uni_pc`, `uni_pc_bh2`, `sa_solver`, `sa_solver_pece` pass the limit: **refused** in the clip scripts; no other script names them |
| ACE-Step 1.5 songs, up to 200 s | 10,000 tokens (derived) | bf16 | below |
| Stable Audio 3 effects, up to 12 s | under 1,000 tokens (derived) | bf16 or fp32 | below |
| `video_fit` fit (a spike) | 399,360 pixels at 480 x 832 (derived) | fp32 | below. Its tracker, `tapnet`, is **not bounded**: its source is gone |
| Hunyuan3D and TripoSR trials | 8,000 and 8,192 query points a chunk (seen in the graphs) | fp16, fp32 | below |

**fp32 models.** ComfyUI picks fp16 or bf16 for every model our graphs load, and no script, graph or service unit passes `--fp32-vae`,
`--fp32-unet`, `--fp32-text-enc` or `--force-fp32`. The `fp32` in `dino_v3_L_naf_fp32.safetensors` is the file's precision, not the run's.

## Output already made

### The June reliefs

Both MoGe meshes of 2026-06-22 are damaged in the lower half of the picture. `prototypes/relief_rays.py` checks each vertex against its own pixel's ray,
where a right mesh has every one.

| File in `prototypes/outputs/` | Vertices | Off their ray | Wrong sign of depth | First pixel off |
|---|---|---|---|---|
| `moge_00001_.glb`, the crate | 563,686 | 382,600 | 183,339 | 524,421 |
| `moge_terrain_00001_.glb`, the canyon | 1,028,331 | 521,034 | 0 | 524,288 |

Made from them, and damaged too:
- `moge_clean.glb`, and the committed `samples-2026-06-22/crate_cleaned_22k.glb`: 67,253 of the lower half's 67,261 vertices off;
- `moge_terrain_clean.glb`: all 131,782 of the lower half's vertices off, and none of the upper half's 173,829.

Not touched: the depth and normal images of the same runs, and `terrain_moge_*`, made from the depth.

**Why we know the cause:** the fault starts at the pixel where today's card stops writing, and the lane's step does the same on both of today's builds.
June's torch was older (the host's was replaced on 2026-07-22) and was not run, so the cause is Supported, not shown on June's own build.

Nothing was remade or replaced. That is the owner's decision.

### Other output

- **WI 1600's Pixal3D crate**, made on `ai2` with no projection guard: not ruled out, thought unlikely. Its voxel count was not recorded. The crates
  counted since had at most 44,586 tokens.
- **MoGe by hand in the service:** not known. Its history was not read.
- **No other output is known to be touched.** WI 1613's fp32 decodes were diagnostics, and no record was found of an asset made with `--fp32-vae`.

## What this does not show

- **`gtr` past the lengths above**, and its other torch builds.
- **The flow model at its ceiling.** 1,769,472 rows of bf16 is past 1,048,576. The wide layers in the table were right at 2,097,153 rows in bf16, but
  the flow model's own widths were not run, nor the int8 kernel.
- **The texture decoder in fp32.** No texture latent is saved. It is built from the same two classes.
- **Convolutions longer than those run.** A 200 s song's last one has 9,600,000 samples.
- **Pixal3D and `RenderMesh` on the host's torch.** v0.22.0, the service's version, has neither.
- **256 to 1024 and 1024 to 256 past 2,097,153 rows**, in fp16 and bf16: too large for the probe. The largest crate saved has 886,656 rows there.
- **Which library stops, and why.**
- **`comfyui_controlnet_aux` and the owner's custom nodes**, which no graph of ours uses.

## For a new lane

Before a lane or a new ComfyUI version runs on `ai2`, look for products with a row per pixel, voxel, vertex, point or latent element, and for
anything run in fp32. Run the doubtful ones through `repro_gemm_sites.py`. Split them at 524,288 rows, as the guards do, or keep them off this card.
