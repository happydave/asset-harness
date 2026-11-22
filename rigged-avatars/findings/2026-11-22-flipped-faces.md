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

1. 20 iterations move every non-rim vertex inside 1.05 of each aperture patch halfway to its neighbours'
   mean, and project it back onto the ellipsoid.
2. Then up to 60 targeted passes relax only the vertices of faces still folded, in index order. A rim vertex
   moves along the rim, and only between two rim neighbours.
3. `EYE_HOLE` and `MOUTH_HOLE` are re-measured, since the masks are normalised to them.

The new row "no face around an aperture points into the head" holds the fix, and `--negative-control tangled`
fails it with the counts above.

What did not work, kept as a warning:

- A whole-rim slide of the mouth (3 iterations) fixed the default's last two corner slivers. But it shrank
  short mouths and distorted them (frog, mushroom, automaton).
- Averaging a rim vertex that has fewer than two rim neighbours dragged it toward the origin.
- Iterating a Python set of vertices made the in-place passes depend on hash order between runs.

![before and after](samples-2026-11-22-flipped-faces/flecks_before_after.png)

## Side effects

- 13 morph amplitudes moved by up to 0.7 mm (eyeBlink 19.0 → 19.7 mm, brows −0.2 mm, mouth shapes ±0.1 mm),
  all above their floors. The resting mouth keeps its size (28.4 × 10.0 mm half-extents).
- The derived brow sits 2.3 mm higher, clear of the untangled lid zone.
- WI 2712's frog keeps 2 mouth folds and its automaton 4; the row reports them. The frog's eye patches also
  carried folded faces of 900–1,500 mm² before the targeted passes, which suggests the carving itself
  misbehaves when the eyes move (a follow-up).
