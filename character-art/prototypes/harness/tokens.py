#!/usr/bin/env python3
"""VTT token export.

The specs are the consumers', not ours (WI 1591 round 3, carried into WI 1611):

  * Roll20  — 280x280 PNG (70 px/square x 4)
  * Foundry — 400x400 WebP de facto; **512x512 minimum** where dynamic token rings are in use,
              and **no baked border** in that case, because the ring is drawn by the VTT and a
              baked one shows up as a double ring.

Every export is a derivative and goes through the provenance guard. The WebP path matters twice
over: WebP strips the PNG `tEXt` chunks that carry the workflow, so a token can never stand in for
its master.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

import provenance as P


@dataclass(frozen=True)
class TokenSpec:
    name: str
    size: int
    fmt: str          # PIL format
    ext: str
    rings: bool = False   # when True: no baked border, and the size floor applies


ROLL20 = TokenSpec("roll20", 280, "PNG", "png")
FOUNDRY = TokenSpec("foundry", 400, "WEBP", "webp")
FOUNDRY_RINGS = TokenSpec("foundry_rings", 512, "WEBP", "webp", rings=True)

SPECS = {s.name: s for s in (ROLL20, FOUNDRY, FOUNDRY_RINGS)}


FIGURE_ALPHA = 128      # alpha at or above this is figure
SIDE_OF_HEIGHT = 0.38   # window side as a fraction of the figure's height: head and upper body
HEADROOM = 0.06         # space above the figure's top, as a fraction of the side
KEEP_OF_LARGEST = 0.005 # a component under this fraction of the largest one's pixels is a speck


_RUN = re.compile(rb"\xff+")


def figure_mask(mask: Image.Image) -> Image.Image:
    """`mask` (mode L, 0 or 255) with every 8-connected component holding fewer than
    KEEP_OF_LARGEST of the largest component's pixels erased.

    A speck far from the figure would otherwise set the figure's top or bottom, and with it the
    whole window. 8-connectivity keeps a one-pixel diagonal, such as a horn tip, joined to the body.
    """
    w, h = mask.size
    data = mask.tobytes()
    parent: list[int] = []

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # Union-find over horizontal runs: a run joins each run on the row above that it touches,
    # diagonals included.
    runs = []
    above: list[tuple[int, int, int]] = []
    for y in range(h):
        row = []
        for m in _RUN.finditer(data, y * w, (y + 1) * w):
            x0, x1 = m.start() - y * w, m.end() - y * w
            i = len(parent)
            parent.append(i)
            runs.append((y, x0, x1, i))
            row.append((x0, x1, i))
            for a0, a1, j in above:
                if a0 <= x1 and a1 >= x0:
                    ri, rj = find(i), find(j)
                    if ri != rj:
                        parent[ri] = rj
        above = row

    size: dict[int, int] = {}
    for _, x0, x1, i in runs:
        r = find(i)
        size[r] = size.get(r, 0) + x1 - x0
    if not size:
        return mask
    floor = KEEP_OF_LARGEST * max(size.values())
    out = mask.copy()
    draw = ImageDraw.Draw(out)
    for y, x0, x1, i in runs:
        if size[find(i)] < floor:
            draw.line([(x0, y), (x1 - 1, y)], fill=0)
    return out


def token_window(img: Image.Image) -> tuple[int, int, int, int]:
    """The square (left, top, right, bottom) a token is cut from an RGBA image, located by its
    alpha channel.

    The framing rule is design-character-art.md D13. It assumes a full-length figure: one cut off
    by the canvas bottom is measured by its visible height. The window is not clamped to the
    canvas; PIL fills the part outside with transparent pixels, the same as a matte's background.
    """
    mask = figure_mask(img.getchannel("A").point(lambda v: 255 if v >= FIGURE_ALPHA else 0))
    box = mask.getbbox()
    if box is None:
        raise ValueError(f"no figure to frame: no pixel has alpha >= {FIGURE_ALPHA}")
    fig_top, fig_bottom = box[1], box[3]
    side = max(1, round(SIDE_OF_HEIGHT * (fig_bottom - fig_top)))
    top = fig_top - round(HEADROOM * side)

    # Centre on the figure's mass within the window's rows, not on its bounding box, which a
    # weapon, wing or tail pulls sideways. A box-filtered resize to one row gives column means.
    band = mask.crop((0, max(top, 0), img.width, min(top + side, img.height)))
    cols = list(band.convert("F").resize((img.width, 1), Image.BOX).getdata())
    total = sum(cols)
    centre = sum(x * w for x, w in enumerate(cols)) / total + 0.5
    left = round(centre - side / 2)
    return left, top, left + side, top + side


def render_token(image: Image.Image, spec: TokenSpec) -> bytes:
    """Frame the figure, resize to the spec and encode. Never composites a border.

    No border is drawn in any path, not only the ring path: a baked border cannot be removed
    downstream, and the VTT draws its own.
    """
    img = image.convert("RGBA")
    img = img.crop(token_window(img)).resize((spec.size, spec.size), Image.LANCZOS)

    buf = io.BytesIO()
    if spec.fmt == "WEBP":
        img.save(buf, format="WEBP", lossless=True, quality=100)
    else:
        img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def export(image: Image.Image, root, character_id: str, target_names, *,
           dest_for=None) -> dict[str, Path]:
    """Export the requested targets. Returns {target name: path written}.

    An unknown target is refused by name rather than silently skipped — the roster asked for
    something the harness cannot produce, and the operator needs to know which.

    `dest_for(path) -> path` lets a caller redirect each destination -- the driver passes
    `provenance.versioned` on a re-run. The default writes the plain path.
    """
    written: dict[str, Path] = {}
    unknown = [t for t in target_names if t not in SPECS]
    if unknown:
        raise ValueError(f"unknown delivery target(s): {', '.join(unknown)}; "
                         f"known: {', '.join(sorted(SPECS))}")

    for name in target_names:
        spec = SPECS[name]
        dest = P.derivative_path(root, character_id, f"token.{spec.name}", spec.ext)
        if dest_for is not None:
            dest = dest_for(dest)
        written[name] = P.write_guarded(dest, f"token:{spec.name}",
                                        render_token(image, spec))
    return written
