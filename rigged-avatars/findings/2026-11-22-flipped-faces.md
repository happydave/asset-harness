# Findings: the dark flecks around the eyes were flipped faces

**Date:** 2026-11-22
**Track:** rigged-avatars
**Work item:** WI 2714
**Verdict:** fixed. Zero flipped faces on the default, Z-Anime and small-feature heads; generator 120/120;
gate 288.

## Cause

`_carve_aperture` lays the lid and lip loops with `inset_region` on a patch selected from the UV sphere's quad
grid, which gives a staircase border. At the staircase corners the inset folds faces over, so they point into
the head. The face materials cull back faces, so each folded face shows the inside of the shell: a dark fleck.

Faces whose winding normal points against the head ellipsoid's outward normal:

| Head | Around the eyes | Around the mouth |
|---|---|---|
| default | 74 | 56 |
| Z-Anime (eye half-extents 50.7 × 72 mm) | 182 | 56 |
| small features | 54 | 56 |

## Fix

`_untangle`, in `build_head` before anything reads the lid positions:

- The mouth rim slides along itself for 3 iterations, smoothing the notches that pinned a fold at each corner.
- Then 20 iterations move every vertex inside 1.05 of each aperture patch halfway to its neighbours' mean,
  and project it back onto the ellipsoid.
- The eye rims stay fixed, because the blink closes onto them.
- `MOUTH_HOLE` is re-measured afterwards, since the lip masks are normalised to it.

The new row "no face around an aperture points into the head" holds the fix, and `--negative-control tangled`
fails it with the counts above.

![before and after](samples-2026-11-22-flipped-faces/flecks_before_after.png)

## Side effects

- The resting mouth's half-height goes from 10.0 to 5.8 mm, because the notch tips were its extremes. The mouth
  now reads closed at rest.
- 14 morph amplitudes moved (mouthSmile 28.4 → 25.8 mm, mouthClose 11.2 → 9.2 mm, eyeBlink 19.0 → 19.7 mm);
  all remain above their floors.
- The derived brow sits 2.3 mm higher, clear of the untangled lid zone.
