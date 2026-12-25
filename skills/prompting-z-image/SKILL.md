---
name: prompting-z-image
description: Use when writing a text-to-image prompt or picking model/steps/cfg for a Z-Image still in ComfyUI — opaque i2v seed frames or standalone storytelling stills.
---

# Prompting Z-Image

## Overview

Z-Image (Tongyi, Lumina2 lineage) is a text-to-image model with a large Qwen-3-4B text encoder, so it
follows natural-language, compositional prompts well. Here it produces **opaque full-scene stills** — the
seed frames for [`prompting-wan-i2v`](../prompting-wan-i2v/SKILL.md), or standalone stills.

## Recipe

| Setting | Value |
|---|---|
| Model | `base` (best for storytelling; `zanime` for illustrated) |
| Steps / cfg | 28 / 4.0 (vendor range 28–50; `generate_still.py`'s `base` default; its `zanime` stays at 20, unmeasured) |
| Sampler / shift | euler / simple, ModelSamplingAuraFlow shift 3.0 |
| Encoder / VAE | `qwen_3_4b` (type `lumina2`) / `ae` |
| Output | opaque RGB — no matte tail |

**Each model has its own ControlNet.** The Turbo file on Base gives noise; the Base file on Turbo is untested. Both load with the core nodes `ModelPatchLoader` +
`ZImageFunControlnet` (ComfyUI 0.22.0 recognises them by their keys; the vendor's cards name only VideoX-Fun).

- **Base:** `alibaba-pai/Z-Image-Fun-Controlnet-Union-2.1` (apache-2.0; on `ai2` the full file is in the shared
  `/opt/comfyui/models/model_patches/` since 2026-12-01, and the lite file in `~notdave/wi2872/models/model_patches/`,
  reached with `--extra-model-paths-config`): full (6.7 GB) and lite (2.0 GB). At
  Base's own 28 steps / cfg 4 it follows a canny control and the image stays a Base image: negatives work and seeds
  still vary inside the layout. Strength (`control_context_scale`, vendor range 0.65–1.00) **1.0 on the full file** for
  layout (canny recall 0.78–0.80 against Base's 0.11 without control), though it paints clearly softer than Base
  alone; **0.7** when finish matters more than exact edges (recall about 0.5, only slightly softer than Base alone).
  Lite at 1.0 follows as closely but comes out over-saturated yellow with heavy outlined stonework; lite at 0.7 is
  softer than full at 0.7. Prefer the full file. Cost at 1280×720: about 58 s with full, 44 s with lite, against 37 s.
- **Turbo:** `alibaba-pai/Z-Image-Turbo-Fun-Controlnet-Union-2.1`, the `…-2602-8steps` file in the shared
  `model_patches/` (8–9 steps, cfg 1, about 15 s). On Base it gives a field of noise at cfg 4 and at cfg 1.

Tested with canny on one painterly interior (two seeds, two control images); pose, depth and other modes are
untested here. The Turbo repository also holds the 2601 generation (adds Scribble), 2602 (adds Gray; the newest),
Tile models, and Lite variants (about 2.0 GB; the card says 1.9 GB) that control more weakly.

**A Base still costs about 37 s at 1280×720 and 41 s at 832×1216 on `ai2`'s R9700 at 28 steps** (27 s and 30 s
at 20 steps; add about 9 s for the first still after a model load). Size a batch as N × that per shot: ten
candidates for a shot is about six minutes, not seconds.

**Base or Turbo.** Turbo is not lower quality: the vendor rates Turbo's visual quality *Very High* against Base's
*High*, and Turbo alone had the RL post-train. What Turbo lacks is **variety and negative control**: diversity is
rated *Low* by design, it runs at cfg 1 (`guidance_scale` 0), so negatives do nothing, and different seeds give the
same face, pose and room. Use **Base** when the job is variety across seeds or a negative must bite (excluding text,
photoreal), including a posed or layout-controlled image (Base's own ControlNet, above), and **Turbo** (9 steps,
cfg 1, about 9 s a still) for one image iterated by its prompt. To vary Turbo, vary the prompt, not the seed.

Do not chain Base into Turbo (a Base latent finished by Turbo at denoise 0.35–0.55): it keeps Base's variety but adds
blotchy skin, a graphic look and legible stray numerals, and beat Base alone at no denoise tested.

## Writing the prompt

- Write **natural-language sentences** (subject → setting → style/lighting/mood), not tag soup. The
  encoder rewards specificity and coherent description.
- Lead with the subject that must be right; put style/lighting after.
- For an i2v seed still, **describe a rich full scene** — it's the whole frame Wan animates, not a sprite.
- Keep it **opaque**: no alpha. A matted/RGBA still makes Wan invent a background and hallucinate text.
- **Weighting syntax does nothing.** `(word:1.2)` is not parsed on this path (the Z-Image tokenizer disables
  weights): the brackets and digits reach the encoder as text, so `(crimson:1.6)` and `(crimson:0.3)` give nearly
  the same image, and both differ from plain `crimson`. Emphasise in words and by position.

## Negatives

Use a defect + unwanted-text guard (`blurry, jpeg artifacts, watermark, text, caption, title, ui,
deformed, extra limbs, bad anatomy`). For painterly or illustrated work, add the photographic register,
`photograph, photorealistic, 3d render, cgi, plastic skin`: Z-Image's default is glossy photoreal and it resists
painting. **Do not** negate "cluttered/busy background" for an establishing
shot — it wants richness. Negatives work on `base` (real CFG); Turbo ignores them.

## Matted icons (RGBA, not a scene)

The "keep it opaque" rule above is for **i2v seed frames**. When the target *is* a cut-out icon
(Slack emoji, small symbol, sprite, a prop for the 3D lane), generate it on a flat key colour and cut that colour out
with `../../2d/cliptools/cliptools.py still`. No background-removal model takes part.

- **Take the ground's wording from `../../2d/prototypes/key_ground.py`.** Z-Image paints a shade near the key, and the
  keyer reads that shade from the picture.
- **Pick a key the subject does not wear.** Green is the default. A green or teal subject takes magenta; one that wears both
  takes blue. A subject in its key's colour is cut away with the ground, and nothing reports it: look at the result.
  Cut a glossy dark subject, and any prop for the 3D lane, with `--strip-lean`, since it mirrors its ground.
  A warm glow takes magenta: over green it fades to lime. Smoky glass fails on green and on magenta.
- **Leave ground around the whole subject.** For an icon, ask for "a small icon, centered on a large {ground}, generous
  empty space around it". Without it the model fills the canvas, and the keyer refuses a picture whose edge is not ground.

## Common mistakes

| Mistake | Correct approach |
|---|---|
| Booru/tag-soup prompting | Natural-language sentences |
| Negating "cluttered background" for an establishing shot | Leave it out; describe fullness positively |
| "Turbo is lower quality" | Turbo's quality is rated higher; choose by variety and negatives (Recipe) |
| Rolling Turbo seeds for variety | Vary the prompt, or use Base |
| The Turbo ControlNet on Base | Base takes its own ControlNet, `Z-Image-Fun-Controlnet-Union-2.1` (Recipe) |
| `(word:1.2)` for emphasis | Say it in words, early in the prompt |
| Matted / RGBA output for i2v | Opaque RGB full scene |
| 20 steps | 28: at 20, figures stay unresolved and prompt details drop; 36 added nothing visible in four tests |

## Explicit AI freedom

Choose composition, lighting, and style wording; `base` vs `zanime` vs Turbo; resolution/aspect; seed; and how
many candidates to generate — no need to ask.

## Source

Preset and traps: `../../music-video/prototypes/generate_still.py` and the music-video Wan-quality
findings entry. Cut-outs: `../../2d/cliptools/README.md`, `../../2d/prototypes/generate_emoji.py` and
`../../2d/findings/2026-09-01-world-of-magic-emoji.md`. Prompt hygiene:
`../../music-video/license-lane.md`. Steps, seconds per still, the handoff, weighting and ControlNet on Base:
`../../character-art/findings/wi1607/` (tickets WI 1607 `spike.md`, 2026-12-01; WI 924's finding F1 for ControlNet
on Base at cfg 1). The Base ControlNet: `../../character-art/findings/wi2872/` (tickets WI 2872 `spike.md`,
2026-12-01). Vendor ratings and ControlNet variants: the Z-Image GitHub README's model zoo and the ControlNet
cards, re-checked 2026-12-01 (tickets `docs/projects/asset-harness/research/web-research-zimage-vendor-recheck.md`).
Photographic negatives: tickets WI 1591 round 1.
