# Findings: cliptools end to end on a synthetic walk

**Date:** 2026-11-26
**Track:** 2d
**Verdict:** works (on a synthetic clip; no generated clip yet)

## Goal

Check `2d/cliptools` end to end on a clip shaped like a generated one before a real Wan clip exists (WI 2791's `[agent]`
check). The input is a walk in place on a drifting magenta key with soft edges, taken to a 48×64 pixel-art row and a 96×128
smooth row. A real Wan clip is WI 2784's first run.

## Tooling

- **Base model:** none. The clip is drawn by `2d/cliptools/make_synthetic_walk.py`.
- **LoRA(s) / ControlNet / adapters:** none
- **Workflow / nodes:** none
- **Other software:** `2d/cliptools` (this commit), NumPy 2.5.1, SciPy 1.18.0, Pillow 12.3.0

## Licensing (commercial / redistribution)

| Artifact | License | Commercial? | Redistribute? | Source |
|----------|---------|-------------|---------------|--------|
| synthetic clip | this repo (MIT or Apache-2.0) | yes | yes | `make_synthetic_walk.py` |
| vendored comfy-sprite-lab code | MIT | yes | yes | `2d/cliptools/vendor/comfy_sprite_lab/SOURCE.md` |

- **Effective output license:** this repo's.
- **Safe for a clean/commercial asset pack?** yes, though these are test images, not assets.

## Hardware

- **Machine / GPU:** `ai`, CPU only, cores 20–23 under a reeve claim.
- **Stack:** Python 3.12.3 venv.

## Inputs

- **Clip:** 33 frames at 384×512 with a gait period of 16 frames:
  - the background drifts from (255, 0, 255) to (190, 20, 240);
  - a Gaussian blur of 1.5 px softens the edges;
  - the outline colour is (25, 20, 30).
- **Run settings:** magenta key, loose 35, tight 70, despill 2; 8 frames, side view (foot mode); anchor `f_0000.png`, target
  height 430 (scale 1.28).

## Steps

1. `python 2d/cliptools/make_synthetic_walk.py CLIP`
2. `python 2d/cliptools/cliptools.py run CLIP OUT_PX --anchor ANCHOR/start.png --target-height 430 --kcentroid 8 --frames 8`
3. `python 2d/cliptools/cliptools.py run CLIP OUT_PX0 --profile OUT_PX/profile.json --kcentroid 8 --erode 0 --frames 8`
4. `python 2d/cliptools/cliptools.py run CLIP OUT_HD --profile OUT_PX/profile.json --smooth 96x128 --frames 8`
5. Each sheet was drawn at 4× (k-centroid) or 2× (smooth) nearest-neighbour on a light and a dark background.

## Result

- **Sample output(s):**
  - [input_f0004.png](input_f0004.png): one input frame;
  - [sheet_kcentroid_erode1.png](sheet_kcentroid_erode1.png), [sheet_kcentroid_erode0.png](sheet_kcentroid_erode0.png) and
    [sheet_smooth_96x128.png](sheet_smooth_96x128.png): the three runs;
  - the `report_*.json` files: each run's full report.
- **What worked, by inspection of the sheets:**
  - no magenta fringe on light or dark;
  - the gap between the legs is clear;
  - the feet sit on one line across all 8 frames;
  - the figure keeps one size.
  - Measured: the most key excess on any opaque pixel is 5, which is the outline colour's own (min(25, 30) − 20). Alpha
    is 0 or 255 in every sheet.
- **Cycle:** period 16 (the clip's), start at frame 4 (the widest stride), picks 4 to 18 in steps of 2, no fallback, in
  all three runs.
- **QC, the same in all three runs for the clip-level metrics:**
  - scale wobble 0.0062, one cycle apart;
  - foot slide 0.0616 per frame over 12 matched contact pairs. A walk in place drags the planted foot backwards, so this is
    the treadmill motion, not an error.
  - colours absent from the anchor: 0.0.
- **Flicker** (finished frames, A → B → A share):

  | Run | Flicker | Palette colours |
  |---|---|---|
  | k-centroid, erode 1 | 0.097 | 8 |
  | k-centroid, erode 0 | 0.135 | 8 |
  | smooth 96×128 | 0.157 | 17 |

  These are high because every picked frame is a different pose: as comfy-sprite-lab's README warns, the measure rises with
  real motion. Read it beside the motion, not as a quality score.
- **What failed / artifacts:** **erode 1 removes the one-pixel outline in k-centroid mode.** Compare the two k-centroid
  sheets. With erode 0 the outline survives and no fringe shows, so for pixel art use `--erode 0`. Smooth mode keeps a thin
  outline at erode 1.

## Repeatability

- Deterministic: the clip is drawn without randomness, and the tool has no random step apart from `palette.build`'s k-means
  seeding, which is seeded at 0.

## Next

- WI 2784's first real Wan clip: tune the thresholds (loose 35, despill 2, erode, τ 0.08) against generated drift and VAE
  edges.
