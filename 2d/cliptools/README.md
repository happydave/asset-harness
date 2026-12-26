# cliptools

Turns a clip generated on a key colour into sprite frames and an atlas, and measures how good the clip was. It also cuts a
single picture out with soft edges ([Stills](#stills)). It is classical code with no models, built for the video-to-sprite
lane (WI 2784) and for clips that our own renders put on a key colour.

```
clip folder (PNG frames on magenta or green)
  -> matte     two-threshold key, despill
  -> cycle     loop period, frames picked by gait phase
  -> register  one scale per character, aligned by foot or head
  -> finish    composite on the key, downscale, re-key, erode, character palette
  -> atlas     grid sheet + JSON (frames, durations, frameTags), indexed PNG
  -> qc        scale wobble, foot slide, colours absent from the anchor, A-B-A flicker
```

## Setup

```
python3 -m venv 2d/cliptools/.venv
2d/cliptools/.venv/bin/pip install -r 2d/cliptools/requirements.txt
```

`ai`'s system Python has no NumPy, so use the venv. It is git-ignored.

## One command

```
2d/cliptools/.venv/bin/python 2d/cliptools/cliptools.py run CLIP OUT \
    --anchor ANCHOR/start.png --target-height 430 --kcentroid 8 --erode 0 --frames 8 --view side
```

- **`CLIP`** is a folder of PNG frames, natural-sorted (`f_2` before `f_10`), all one size.
- **The anchor** is the character's reference frame at the clip's size. It is usually a start frame, kept in a folder of its
  own: the tool refuses an output folder that is the clip's folder or the anchor's folder, lies inside either, or contains
  either. A step that writes one named file (`profile`, `palette`) refuses that file inside a folder it reads. Every path a
  step writes is checked too, before anything is written: a link under the output folder that leads out of it (or into the
  clip or anchor folder), a file with more than one hard link, and an atlas name that leaves the folder (`..`, an absolute
  path) are refused. So is a write onto a file the step reads: an input frame, the anchor, a profile or a palette that is
  a link to a path the step writes. `run` refuses an atlas name whose files would be another of its outputs (`--name
  palette`, `profile` or `report`, or a frame under `frames/`), and an atlas name with a folder part (`sub/x`) needs that
  folder to exist, as does the folder of the file `profile` or `palette` writes. An output folder that is, or lies below,
  a link to nothing is refused. So is a file `profile` or `palette` writes that is a folder, a link whose target names a
  missing folder (as `gone/../p.json` does), or a chain of more than 40 links. The same holds under an output
  folder: a file a step writes there that is a folder (other than `run`'s `frames/`), or a link through a missing
  folder that the step does not make, is refused; so is any write whose lookup follows more than 40 links, counting
  those in its folders. A step also refuses a write you may not make: a file you cannot write, or a new file or folder
  in a folder you cannot write.
- **`--target-height`** is the figure's height in working pixels.
- **Profile:** the first `run` writes `OUT/profile.json`, which records the scale, the foot and head pivots, the key, the
  working size, and the anchor's path and sha256. Pass it to every later clip of the character with `--profile`, in place of
  `--anchor` and `--target-height` (giving both is refused), so they share one scale. `run` refuses a profile whose anchor has changed.
- **Downscale:** `--kcentroid F` gives pixel art (the working size must divide by F); `--smooth WxH` gives smooth sprites.
- **`--view`:** `side` picks by leg spread and registers by the feet; `front` and `back` pick by foot lift and register by
  the head (`--mode` overrides).
- **`--period P`:** use `P` as the loop period instead of searching. A loop that is not a whole number of frames repeats
  exactly only after several cycles (21.33 frames repeats at 64), and the search takes that repeat, so its picks span
  several gaits. `P` must be one the search scores: `max(4, --frames // 2)` to `0.8 × (clip frames − 1)`, rounded down.
- **`--margin M`:** adds `M` transparent px on the left and the right of the canvas before registering, for a wide stride
  that would leave it. A refusal on the left or right side names the smallest margin that fits every pick. `M` is a
  multiple of the k-centroid factor. The finished frames are wider by `2M` working px; a `--smooth` size is still the
  output size. A profile is made for one canvas: a profile written by `run --margin M` takes `--margin M` again.
- **Number ranges:** `--target-height` takes 1 or more; `--tau` 0 or more; `--fps` above 0 and below 2000, since the atlas
  gives a frame's duration in whole ms; `--hold` and `--merge` any number. `inf` and `nan` are refused for all five. A
  value out of range is refused before anything is read or written.
- **Registration:** a frame is scaled about its foot or head pivot, then shifted towards the anchor's pivot, by a multiple
  of `F` with `--kcentroid F`. A pivot is the mean opaque column in a band at that end of the figure. The shift takes a
  band of 3% of the anchor's height for every frame, so a change at the other end of the figure does not alter it. A
  steady figure can still move by one step when its pivot is near the middle between two.
- **Palette:** with no `--palette`, `run` builds one from this clip. For a character with several clips, build one palette
  over all their finished frames (`palette`) and pass it to each.
- **`--merge`** (default 0.04) joins palette shades closer than this OKLab distance. If it joins a tone the figure needs,
  a patch takes another material's colour and changes shape from cell to cell: tan on a grey shield, for example. Try
  `--merge 0.03`, then look at the whole sheet, since a lower value can put such patches elsewhere.

`OUT` gets `frames/` (the finished frames in pick order, named `<pick>_<source frame>`), `<name>.png` and `<name>.json`
(the atlas), `<name>_indexed.png` and `<name>_palette.png`, `palette.json`, `profile.json`, and `report.json`, which holds
every parameter and each step's report. `run` writes nothing until every step, QC included, has passed, so a refusal leaves
no output folder.

Each step is also a subcommand: `matte`, `cycle`, `profile`, `register`, `finish`, `palette`, `atlas` and `qc`.
`cliptools.py <step> -h` lists the options. `cycle`, `register` and `qc` take matted folders (the output of `matte`).
`atlas` names each row after its folder, so give `--names` for folders that share a name, such as several runs' `frames/`.
`atlas --palette` refuses frames with a colour outside that palette; finish them with it first.

## Matting

- **Key excess** is how far a pixel leans to the key: `min(R, B) − G` for magenta, `G − max(R, B)` for green.
- **Tight band** (`--tight`, default 70): cleared everywhere, so gaps the figure encloses, such as between the legs or under
  an arm, are cleared.
- **Loose band** (`--loose`, default 35): cleared only where its region touches the frame border, so a figure colour that
  merely leans to the key survives inside the figure.
- **Despill:** figure pixels within `--despill` px (default 2) of the background lose their key excess.
- **A figure that wears the key colour** is cleared with the background. The tool refuses a frame it clears completely.
  Render that character on the other key.

## Stills

```
2d/cliptools/.venv/bin/python 2d/cliptools/cliptools.py still PICTURE OUT.png --key green
```

`still` cuts out one picture painted on a green, magenta or blue ground (WI 3626). It writes an RGBA PNG with partial
transparency where the ground shows through, and `OUT.cutout.json` beside it. The clip steps above keep their own two-threshold
keyer, whose alpha is all or nothing.

- **The ground is read from the picture.** Our generators paint a shade near the key and often shade it across the frame, so
  the keyer fits the ground at every pixel. Alpha is one minus the share of that ground's key excess a pixel still has, and
  the ground's share is taken out of the colour. A shadow on the ground is cleared with it.
- **Clear pixels near the subject carry its colour,** so a resize brings in no key colour.
- **`--strip-lean`** takes every lean to the key out of the subject too, for one that mirrors its ground, such as black metal.
  It greys any colour of the subject's own that leans to the key. The 3D lane's inputs are cut with it.
- **Refusals,** with nothing written: a ground whose key excess is under 30, so it is not the key named; less than 90 % of a
  16 px outer ring is ground (`--min-ring` lowers that for a subject that reaches the frame on purpose); a result that is all
  clear; an input that already has transparency.
- **The report** holds the key, whether the lean was stripped, the input's sha256, the ground measured, and the shares
  clear, partial and opaque.
  `inner_partial` is the partial share well inside the subject. It is high for glass and for a subject that wears its key,
  so read it beside the picture.
- **What it cannot tell apart,** and does not report, so look at each cut-out over a light and a dark ground
  ([pictures](../findings/2026-12-25-key-colour-cutouts.md)):
  - A subject that wears the key colour is cut away with the ground, or left see-through.
  - Dark see-through glass measures the same as a shadow, and is lost.
  - Pale hair beside a deep cast shadow, tinted by the ground's light, comes out partly see-through at its edge.
  - A black cast shadow with no key colour left in it, as inked styles draw, is kept as part of the subject.

`plain.py` does the same for a picture already made on light, plain ground. It is a module with no command here: its caller names
each gap the subject encloses, since white ground and a white highlight look the same. DWA's sheets are cut with it
([finding](../findings/2026-12-25-dwa-sheets-without-birefnet.md)).

A script without NumPy calls it through `still_client.py`, which uses the interpreter in `CLIPTOOLS_PYTHON`, else this
folder's `.venv`. The generators' ground wording is in `../prototypes/key_ground.py`; when a picture is refused, they delete
the cut-out an earlier run left under the same name.

## Reading the QC report

Inside `run`, each metric names the frames it read:

| Metric | Frames | Reading |
|---|---|---|
| `scale_wobble` | every matted clip frame | Height ratio of frames one period apart (same gait phase). 0 is steady; with no period it falls back to a pose-confounded range |
| `foot_slide` | every matted clip frame | Horizontal drift of ground contacts per frame, as a share of figure height. About 0 for an idle; a walk in place drags the planted foot backwards at a steady rate (the treadmill), so read the signed mean |
| `absent_colours` | the picked frames, matted, at working size | Share of opaque pixels more than τ (`--tau`, 0.08 OKLab) from every colour of the anchor's palette |
| `flicker` | the finished, palette-assigned frames | Share of pixels going A → B → A over three frames. It rises with real motion as well as noise, so read it beside the motion. It is not applicable on unquantised frames |

Each metric reports the per-frame values and the counts behind it (frames, matched contact pairs, distinct colours) and
says "not measured" rather than give a number it has no data for.

## Defaults to tune

The thresholds (loose 35, tight 70, despill 2, τ 0.08) have been checked only on a synthetic clip
([findings](../findings/2026-11-26-cliptools-synthetic/findings.md)). For pixel art, use `--erode 0`: erode 1 removes the
one-pixel outline at the final scale. WI 2784's first generated clips set the real values.

## Tests

```
2d/cliptools/.venv/bin/python 2d/cliptools/test_cliptools.py
2d/cliptools/.venv/bin/python 2d/cliptools/test_plain.py
```

Plain python with no pytest, in the style of `../prototypes/test_build_atlas.py`. It exits non-zero on any failed check.

After a change to registration, finishing or the palette, also build the sprites of a few real clips with the old code and
the new, and look at each one that differs.

## Licences

The code is this repo's (MIT or Apache-2.0). The runtime dependencies are NumPy (BSD-3-Clause, with bundled 0BSD, MIT, Zlib
and CC0 parts), SciPy (BSD-3-Clause) and Pillow (MIT-CMU). `vendor/comfy_sprite_lab/` holds code from
[comfy-sprite-lab](https://github.com/themessie/comfy-sprite-lab) under its own MIT licence:

- `palette.py` and `pixelops.py`, unchanged;
- `gait.py`, adapted.

[SOURCE.md](vendor/comfy_sprite_lab/SOURCE.md) gives the commit and hashes; the tests fail if a vendored file changes.
