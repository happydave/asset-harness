# Findings: Deadweight Acquisitions' six sheets, cut out again without BiRefNet

**Date:** 2026-12-25
**Track:** 2d
**Verdict:** works

## Goal

BiRefNet cut out the 22 sprites of Deadweight Acquisitions (the game), and it fails our licence rule. This makes the six sheets
again with no model in the cut-out (WI 3667). Each sprite is cut from its original render, so the art stays.

## Route

- **The renders are clean.** The generators saved each picture straight from the decoder, before BiRefNet read it.
  The 22 that shipped are in [`sources/`](samples-2026-12-25-dwa-sheets/sources/sources.json) as lossless WebP. Each was found
  by comparing every saved cut-out with the game's frames, not by its number: the folder also holds rolls that never shipped.
- **The cut is arithmetic.** [`plain.py`](../cliptools/plain.py) cuts a subject off light, plain ground.
  [`recut_dwa_sheets.py`](../prototypes/recut_dwa_sheets.py) reads the 22 renders, checks each against its listed hash, and writes
  the sheets.
- **No GPU.** All 22 take about 14 s on four cores of `ai`.

```
2d/cliptools/.venv/bin/python 2d/prototypes/recut_dwa_sheets.py [--game GAME/public/assets]
2d/cliptools/.venv/bin/python 2d/prototypes/test_recut_dwa_sheets.py
```

## Licensing

| Component | License | Commercial output? | Redistributable? | Source |
|-----------|---------|--------------------|------------------|--------|
| Z-Image Turbo | Apache 2.0 | yes | yes | Tongyi-MAI |
| Z-Image Fun ControlNet Union 2.1 | Apache 2.0 | yes | yes | alibaba-pai |
| `plain.py` | ours, no model | yes | yes | this repo |

- **Effective output license:** Apache 2.0. The six records are `clean`.
- **The older sheets stay `conditional`.** So do the "old" rows in the picture below, which is a record and not an asset.

## Old beside new, in the built game

![The 16 views, old above new](samples-2026-12-25-dwa-sheets/old-beside-new.webp)

- **Size and place are the same** in this picture, but for the hauler and `iron`, whose frames are about 1 % wider and 0.4 % narrower.
- **`planet-5` looks different.** BiRefNet had cleared most of the white planet, so the game showed it dark and see-through. The
  render is a bright ice world, and now the game shows that. `planet-2` and `ice` were thinned too, less.
- **The hauler's side pods keep the pale rim** that is painted in the render.
- **A faint grey haze around the old planets and small asteroids is gone.** It was specks that BiRefNet left.

## Sizes

Those specks reached the frame's edge, so the old trim kept the render's whole frame for 11 sprites, and the game scales a sprite
by its frame. The planets span 0.84 of theirs. `ice`, `rare-metals` and `unknown` spanned under half, so they were drawn at under
half the size of `iron` and `silicates`.

- **The three asteroids are now trimmed like the other two** (WI 3670, owner). The game already placed its miners and their legs
  for a full-size rock, so the legs now grip one that is drawn.
- **The planets stay at 0.84** of the radius the game's code asks for. Taking the cell out of their sheet would fill it.

![Each asteroid before and after, alone and with a miner](samples-2026-12-25-dwa-sheets/asteroid-sizes.webp)

## What this cut cannot do

- **It cannot tell a gap from a white highlight.** Each gap that the subject encloses is named by a point: 15 of them, in `miner`,
  `hub`, `solar` and `dock`. They were found by eye. A missed one stays filled with ground, and a point on a highlight clears it.
- **Two bright strips in `solar`'s base** are one or two pixels wide and could be trim or ground. They are kept as trim.
- **It needs light ground.** For a new picture, paint the subject on a key colour and use
  [`still`](../cliptools/README.md#stills), which has no gaps to name.
