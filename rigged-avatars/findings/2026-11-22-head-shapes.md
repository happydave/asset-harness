# Findings: a parametric head surface

**Date:** 2026-11-22
**Track:** rigged-avatars
**Work item:** WI 2720

## What changed

The head is `|q| = S(u)` in normalised coordinates: the `HS` ellipsoid times
`1 + HEAD_JAW + HEAD_CHIN + HEAD_CHEEK + HEAD_FOREHEAD + HEAD_MUZZLE + HEAD_EYE_BUMP` terms. Each term is a
generator constant that a character sets in `params`. Sphere vertices move radially to `S` before carving.

- `_shell_depth` solves the shaped surface by bisection, except for the eyeball gap rule's reference, which
  stays on the ellipsoid.
- `_outward` uses the surface's gradient.
- `_onto_head` (the untangle's projection) scales to `S`.
- The volume row compares against `S`.
- With every term at 0 the default head is exactly as before: morph figures identical, gate 288.
- A new row checks that the nose stands out of the face, measured against the built shell. With
  `_shell_depth` left on the ellipsoid, the fox's nose sank 35 mm inside its muzzle and only this row
  caught it.

## The characters

![faces](samples-2026-11-22-head-shapes/faces.png)
![animals](samples-2026-11-22-head-shapes/animals.png)
![others](samples-2026-11-22-head-shapes/others.png)

- Heart (pointed chin, wide cheeks), square (wide jaw) and long (tall forehead, narrow jaw) faces read as
  their shapes.
- The fox now reads as a fox: a strong, narrow muzzle and a white chin, replacing the red panda's cheek
  circles.
- The bear cub has a short muzzle, and the frog's eyes bulge on top.

| | Generator | Gate |
|---|---|---|
| default | 120/120 | 288 |
| 12 characters | every row | 260 (owl 245: its small, skin-coloured mouth; fixed in WI 2716) |
| frog, automaton | all but the flipped-face row (WI 2718) | 260, 254 |
| fox | all but the position-registration row (a UV fold at the muzzle-tip lip, WI 2716) | 260 |

The fox's miss is one lower-lip vertex at the muzzle tip whose texel was painted from 2.5 mm away, though
every neighbouring texel is within 1 mm. Unexplained (Inconclusive); recorded on WI 2716, since the paint
there looks right on the renders.
