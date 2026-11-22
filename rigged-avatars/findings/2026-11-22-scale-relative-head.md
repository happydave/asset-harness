# Findings: the stylized head's dependent constants follow its features

**Date:** 2026-11-22
**Track:** rigged-avatars
**Work item:** WI 1529
**Verdict:** works. The default head is unchanged, and the Z-Anime proportions WI 1371 could not build
now build and pass the generator and the gate.

## What changed

- **Inset thickness** is a fraction of the patch's smaller half-extent (0.008 m on the default head).
- **Eyeball radius** follows the eye hole's corner distance. **Depth** starts at the default's gap behind the
  shell at the eye centre, then is pushed back until no vertex of the built shell sits inside the ball in front
  of its equator. A ball that cannot fit in front of the head's centre plane stops the build.
- **Brow**: a derived brow sits the default's gap above the eye patch, then lifts until its band clears the
  highest lid vertex a blink moves. With the default `BROW_AZ`, the fixed gap alone overlaps the patch by 3 mm at any proportion. The
  default passes only because no moving vertex sits in that overlap; the small-featured head had two.
- **Morph amplitudes** scale with one feature ratio per shape (`arkit52.NOMINAL_FEATURE`). The nominal
  scales with it through `arkit52.nominal_mm`, which the generator and the gate both call. The manifest
  carries the ratios as `feature_scale`.
- A new check: **the eyeball fills its aperture seen from the front**. Without it the old fixed ball at
  Z-Anime proportions passed every check while leaving a hollow socket.

## Results

| Head | Generator | Gate |
|---|---|---|
| default | 107/107; 105 original rows' details and 29 morph figures identical; glb/vrm/vrm0 byte sizes equal | 282 |
| Z-Anime, the spike's brow (`BROW_CZ 1.292`) | 107/107 | 282 |
| Z-Anime, derived brow | 107/107 | 282 |
| small features (eye 36 × 28, mouth 40 × 24 mm half-extents) | 107/107 | 282 (run before the fills row was added; that row changes no export) |

Z-Anime's eyeball: radius 57.8 mm; the gap rule asked for 86.8 mm depth, and the fit settled at 76.6 mm.

[`samples-2026-11-22-scale-relative-head/sheet_1529.png`](samples-2026-11-22-scale-relative-head/sheet_1529.png)
shows the four heads across neutral, blink, jawOpen, smile, surprised and angry. Every eye is filled.
`jobs_1529.json` holds the four jobs for `spikes/head_fit/head_render.py --full NAME [--previews]`.
`compare.py` diffs two evidence files and exits non-zero if the default drifts.

## Not fixed here

- **Large apertures show dark flecks** at the eyes' upper corners at rest and dark shards above the lid on
  blink; the default has the corner flecks too, smaller. None of the generator's or the gate's checks see this. It is WI 2714.
- The hair chains and head collider still use head-scale absolutes (`HAIR_SIDE_X`, `HEAD_COLLIDER_R`), so a
  head with a different `HS` is not covered.
