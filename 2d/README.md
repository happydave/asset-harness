# Track: 2d

**Status:** 🟢 generate→atlas pipeline working end-to-end on the clean stack (Z-Image + Fun
ControlNet, and a key-colour cut-out with no model, on `ai2` gfx1201). Validated:
[single sprite](findings/2026-06-21-dwa-hauler-zimage-controlnet.md),
[style-coherent fleet + atlas](findings/2026-06-21-fleet-style-anchor-and-atlas.md), and a
[grid/slot station-module kit](findings/2026-06-21-station-modules-grid-kit.md) whose ports
tile, and a [radially-symmetric spider-miner body](findings/2026-07-03-dwa-spider-miner.md) for
DWA WI 813. The hauler now renders **in-game in DWA**. The sprites DWA ships are
[cut from the same renders with no model](findings/2026-12-25-dwa-sheets-without-birefnet.md) and are `clean`.
The older sample sheets, and the emoji below, were cut out by BiRefNet, which fails our licence rule:
they are `conditional`, not cleared to ship. The
generators also expose a selectable
**Z-Image Base** engine (`--model base`, full CFG + working negative prompts, Apache 2.0) alongside the
default Turbo, for stylized/anime txt2img and LoRA-training data —
[findings](findings/2026-07-14-zimage-base.md) (Base is a **txt2img** engine here; the Turbo-trained
ControlNet does not transfer, so ControlNet-driven sprites stay on Turbo). A second, non-game output shape is now validated as well:
**small symbolic icons** (Slack emoji) via txt2img + the same cut-out, gated against a
[delivery-target spec](../docs/delivery-targets/slack-emoji.md) and judged at display size —
[findings](findings/2026-09-01-world-of-magic-emoji.md). Remaining polish: data-driven
port/rotation manifest, more module types, and the DWA-side composed-base render.

## Purpose

Repeatable generation of 2D, game-ready raster assets:

- **Sprites with clean alpha** — ships, units, props, asteroids, nets (DWA; Scrapper's Soul).
- **Tiling textures** — seamless ground/material tiles.
- **Backdrops / skyboxes** — large static backgrounds, equirectangular panoramas, planet/LOD art.

This is the first track because 2D generation is the most mature, the feedback loop is
minutes, and it lets us validate the *whole harness shape* (spec → generate → post-process →
engine-ready output + provenance) at lowest risk.

## Target outputs

- PNG with premultiplied/straight alpha, trimmed.
- Packed texture atlas + JSON (Phaser/Ebitengine consumable).
- Seamless tiles verified by edge-wrap inspection.

## The hard problem: style coherence

Individually-nice assets that don't share a visual language look worse than mediocre hand art.
Each consuming game needs a **style anchor** (LoRA / fixed reference set via IPAdapter / locked
palette / reused workflow + seed discipline) that every asset passes through. Validating an
anchor approach is an explicit goal of this track, not an afterthought.

## Plan of attack

1. **Discovery** — pick base model (SDXL vs Flux), confirm it runs locally, survey
   alpha/background-removal (rembg, SAM) and atlas packing options.
2. **Prototype** — one DWA hauler end-to-end: concept → consistent top-down angle (ControlNet
   from a posed primitive) → clean alpha → atlas → rendered in Phaser. Capture in `findings/`.
3. **Harness** — fold the working path into a parameterized Python script + ComfyUI API
   workflow; document it here and flip status to 🟢.

## Contents

- **Clips to sprites.** [`cliptools/`](cliptools/README.md) turns a clip generated on a key colour into registered,
  palette-locked frames and an atlas, with QC numbers (two-threshold matting, gait-phase picking, one scale per
  character). It is classical code with no models. It has been checked end to end on a synthetic walk
  ([findings](findings/2026-11-26-cliptools-synthetic/findings.md)); real clips come with WI 2784. Its `still` command
  cuts one picture out with soft edges, for every generator here, the character lane and the 3D lane's inputs.
- **Small symbolic icons (Slack emoji).** [`prototypes/generate_emoji.py`](prototypes/generate_emoji.py)
  (txt2img + cut-out, no ControlNet) and [`prototypes/emoji_post.py`](prototypes/emoji_post.py)
  (fit → spec gate → display-size contact sheet) target
  [`docs/delivery-targets/slack-emoji.md`](../docs/delivery-targets/slack-emoji.md). Judge these at
  16–32 px, not at 128 px — see [findings](findings/2026-09-01-world-of-magic-emoji.md), which
  describes the white-ground route used until 2026-12-25.
- [`discover.md`](discover.md) — generation-stack discovery: installed models on `ai2`,
  **license matrix** (clean engine = Z-Image Turbo; FLUX.2 Klein 9B is non-commercial), and
  remaining gaps. **Read this first.**
- `findings/` — one filled-in copy of [`../_template/findings.md`](../_template/findings.md)
  per experiment.
- `prototypes/` — workflows, scripts, and representative sample outputs. Run
  `python3 prototypes/test_build_atlas.py` to regression-check the atlas post-processing
  (trim / alpha-threshold / packing; stdlib + PIL, no pytest, exits non-zero on failure), and
  `python3 prototypes/test_key_ground.py` to run every generator against a stand-in server.
  `cliptools/.venv/bin/python prototypes/test_recut_dwa_sheets.py` makes DWA's sheets again and checks them.
