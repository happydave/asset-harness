# Findings: batched matrix products in the lanes that run on `ai2`

**Date:** 2026-12-19 · **Work item:** WI 3284 (tickets) · **Host:** `ai2`, R9700 (gfx1201), kernel 7.0.0-44 ·
**Builds:** torch 2.10.0+rocm7.2.4 in the images, 2.10.0+rocm7.0 in `/opt/comfyui-env` ·
**Evidence:** tickets `docs/pending/3284-ah-ai2-batched-products-other-lanes/`; for `gtr`, `docs/pending/3363-ah-gtr-matrix-fault-test/evidence/`

## Verdicts

- **On this card a batch of more than 65,536 matrices comes out wrong in fp16, bf16 and fp32.** The first 65,536 results are right
  and the rest are never written, with no error. Both torch builds do it, at all eleven shapes tested. fp64 was right in every
  cell that ran.
- **One lane in use passes the limit, and it is guarded:** the TRELLIS.2 mesh tail on ComfyUI v0.37.2 (`rocm_bmm_guard`, WI 3278).
- **Two lanes must not run on `ai2` as they are:** the v0.34.6 rollback's mesh tail, which has no such guard, and `video_fit` with
  more than 65,536 frames x tracks. Their READMEs say so.
- **`gtr` (gfx1151) does not have this fault** (WI 3363, 2026-12-20): each cell that ran was right, on both torch builds there, one of them the same
  version as `ai2`'s images. Its lanes need no guard for batches.
- **The other lanes stay below it.** The closest is Pixal3D's feature upsampler, at exactly 65,536, which is right.

## The limit, measured

`prototypes/trellis2-comfyui/repro_batched.py`, twice on each build; all four tables are the same. "Filled" is a result buffer
holding 0.5 beforehand: past index 65,535 each result still held it.

| Precision | Right up to a batch of | First wrong batch, and index | Shapes |
|---|---|---|---|
| fp16, bf16, fp32 | 65,536 | 65,537, at index 65,536 | 11 of 11 |
| fp64 | the largest that ran: 1,048,577 at six shapes, 200,000 at 1x32x32, 131,072 at 1x64x64 and 64x64x64, 65,537 at 1x64x81 and 1x81x64 | none | 11 of 11 |

Shapes, as rows x inner x columns: 1x4x1, 1x4x4, 3x3x1, 3x3x3, 4x4x4, 1x16x16, 1x32x32, 1x64x64, 64x64x64, 1x64x81, 1x81x64.
Cells above 2^29 elements were skipped, and the logs name each one.

**On `gtr`** (Radeon 8060S, gfx1151; WI 3363, 2026-12-20) the same script ran twice on each of two builds: torch 2.10.0+rocm7.2.4, in the TRELLIS.2
lane's image, and 2.13.0+rocm10.0.0, in the ComfyUI service's. The four tables are the same:

| Precision | Right up to a batch of | First wrong batch | Shapes |
|---|---|---|---|
| fp16, bf16, fp32, fp64 | the largest that ran: the sizes in the fp64 row above | none | 11 of 11 |

## The lanes

"Recorded" was seen by `batch_sizes.py` as the product was made. "Derived" was worked out from the code and the model file. Attention
counts as batch x heads, which is what it is when torch carries it out as a batched product. ComfyUI may join the positive and
negative prompt in one batch, so derived figures for a sampled model are doubled; our graphs' `batch_size` is 1, or 4 in four
places.

| Lane on `ai2` | Site | Precision | Largest batch | Verdict |
|---|---|---|---|---|
| TRELLIS.2 mesh tail, v0.37.2 | `qem_decimate.py` 400, one per edge | fp32 | millions (derived) | passes the limit; **guarded** |
| the same, `RemeshMesh` with `qef` on | `remesh.py` 398, 400, one per vertex | fp32 | millions (derived) | guarded, but the solve after it is not: keep `qef` off |
| TRELLIS.2 mesh tail, v0.34.6 rollback | the same two files, byte for byte | fp32 | millions (derived) | **passes the limit, no guard: do not run** |
| TRELLIS.2 texture tail | `uv_unwrap/parameterize.py` 326 to 338, per chart | fp64 | 128 (the code's bound) | safe |
| TRELLIS.2 and Pixal3D sampling | attention, 12 heads | bf16 | 24 (derived) | safe |
| | DINOv3 and MoGe encoders, 16 heads | fp16 (corrected, WI 3334: `fp32` was DINOv3's file name) | 16 per image (derived) | safe |
| | int8 rotation, `comfy_kitchen` | the layer's | none: the HIP kernel makes its input contiguous first. On the fallback path, one per token if the input is not: 44,586 for one crate (recorded) | safe |
| Pixal3D (run once on `ai2`, v0.34.6, WI 1600) and multi-view (not run there) | `naf.py` 111, 120: 128 x 128 x 4 heads | fp16 | **65,536** (recorded) | safe, with nothing to spare |
| Mattes: 2d sprites and emoji, character art, TRELLIS.2 | BiRefNet window attention at 1024 | fp16 | 2,904 (recorded) | safe |
| | the same at 2048 (BiRefNet-HR) | fp16 | corrected, WI 3334: 2,904, as ComfyUI resizes to 1024 for every BiRefNet file | safe |
| MoGe reliefs (`run_moge.py`) | attention, 16 heads | fp16 | 16 (derived) | safe |
| Z-Image and its Fun ControlNet: 2d, pbr albedo, mechanical-kit part materials, vfx flames, stills, wi2872, wi1607 | attention, 30 heads | bf16 | 240 (derived) | safe |
| | Qwen3-4B text encoder, 32 heads | bf16 | 64 (derived) | safe |
| SDXL: character-art harness, checkpoint search, group shots | UNet attention, 20 heads | fp16 | 160 (derived) | safe |
| | face and hand detectors (YOLOv8), upscaler (RealESRGAN anime 6B) | - | none: the files hold no attention layer | safe |
| Qwen-Image-Edit 2511: turnarounds, side views | attention, 24 heads; text encoder, 28 | int8 and bf16; fp8 | 56 (derived) | safe |
| Wan2.2 i2v: music video, `wan_action`, `video_fit`'s clips | attention, 40 heads; umt5, 64 | fp8 or fp16; fp8 | 128 (derived) | safe |
| Wan Fun-Control: `funcontrol_hit` | attention, 40 heads; umt5, 64 | fp8 | 128 (derived) | safe |
| Wan-Animate-2: `animate_hit`, wi2784 | attention, 40 heads, the whole clip in one sequence; umt5, 64 | bf16; fp8 | 128 (derived) | safe |
| Every image and video VAE above | middle attention, one head per frame | the VAE's | the frame count (derived) | safe |
| ACE-Step 1.5: music video, music, narrated-video beds | attention, 32 heads | bf16 | 256 (derived) | safe |
| Stable Audio 3 sound effects | VAE chunked attention, 12 s | bf16 preferred by the loader | 24 and 792, its two configurations (recorded) | safe |
| | model attention, 24 heads | fp32 file | 192 (derived) | safe |
| `video_fit` fit (a spike; its environment is gone) | `fit.py` 276, 304, frames x tracks, 3x3x1 | fp32 | 19,600 at 49 x 400 (recorded) | **passes the limit with more tracks or frames** |
| Hunyuan3D and TripoSR trials | attention | fp16, fp32 | batch x heads, tens (derived) | safe; abandoned |

**On `ai2` but not torch on this card:** the Blender work (mechanical-kit's parts, clips, control_render, shape_set, stage);
`nan_split.py`, which reads files; and foundry's llama.cpp models, the music-video VLM judge's among them. **On `ai`, not `ai2`:** the music-video scorers, Kokoro, and `cuda-comfyui-ai`. **Never run
there:** `trellis2-clean`, retired.

## One ComfyUI node family to keep off `ai2`

The Bernini nodes, in v0.34.6 and v0.37.2, reach an fp32 product with one matrix per token and frequency (`comfy/ldm/wan/model.py`
676 to 682). That passes the limit on ordinary videos, and nothing guards it. No graph of ours uses them.

## Output already made

- **Meshes finished on `ai2` before `rocm_bmm_guard`** (WIs 1741, 1767 and 3214) went through the wrong product: WI 3278 measured it
  in that same tail. They are rougher than they should be, and were not remade. `gtr` made the other
  lanes' meshes; their work on `ai2` was Blender's, on the CPU. WI 1600's Pixal3D crate met NAF at 65,536, which is right, and was not
  decimated.
- **No other output is known to be touched.** No other lane in the table above passed the limit at the sizes our graphs use.

## What this does not show

- **`gtr` past those sizes**, and its other torch builds.
- **Which library stops at 65,536.** The logs list what was loaded, not what served the call.
- **Linear layers, one by one.** A linear layer on a non-contiguous input is also a batch, over the leading dimensions. The sites near
  the limit were recorded at run time; the rest were judged from the code.
- **`tapnet`** (`video_fit`'s point tracker), whose source is gone from `ai2`, and the preprocessor pack `comfyui_controlnet_aux`,
  installed there but used by no graph of ours.

## For a new lane

Before a lane or a new ComfyUI version runs on `ai2`, look for batches that can pass 65,536: `bmm`, `einsum`, `@` on tensors of three or
more dimensions, and attention over windows, voxels, edges or points. Record a doubtful one with `batch_sizes.py`. Split it at
65,536, as `rocm_bmm_guard` does, or keep it off this card.

To list the lanes again, search the scripts for `ai2` as well as the documents: several name it only as their default server.
