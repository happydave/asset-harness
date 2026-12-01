#!/usr/bin/env python3
"""Tests for token export. Plain `python3 test_tokens.py`, no pytest."""
import io, sys, tempfile
from pathlib import Path
from PIL import Image
import tokens as T, provenance as P

FAILS = []
def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond: FAILS.append(name)

HEAD, BODY = (0, 200, 0, 255), (200, 40, 40, 255)


def framing_checks():
    """WI 1638: the token frames the head and upper body of wherever the figure stands.

    The fixture's figure is low and left in a tall canvas, so a crop from a fixed fraction of the
    canvas misses it. Its tail reaches right below the token's rows, so centring on the bounding
    box rather than on the mass within the window moves the head off-centre. Expected values follow
    from the rule on this fixture: figure top 500, height 800, side 304, window (48, 482, 352, 786),
    scale 280/304.
    """
    src = Image.new("RGBA", (600, 1400), (0, 0, 0, 0))
    # The head at alpha 200 is figure; the speck at alpha 100 is not. Moving the figure threshold
    # to either side of them moves the window's top.
    src.paste(HEAD[:3] + (200,), (160, 500, 240, 600))
    src.paste(BODY, (100, 600, 300, 1300))
    src.paste(BODY, (300, 1100, 560, 1300))
    src.putpixel((590, 5), (255, 255, 255, 100))
    tok = Image.open(io.BytesIO(T.render_token(src, T.ROLL20))).convert("RGBA")
    w, h = tok.size
    px = tok.load()
    opaque_rows = [y for y in range(h) if any(px[x, y][3] >= 128 for x in range(w))]
    head = [(x, y) for y in range(h) for x in range(w)
            if px[x, y][3] >= 128 and px[x, y][1] > 150 and px[x, y][0] < 60]
    head_rows = {y for _, y in head}
    head_cx = sum(x for x, _ in head) / len(head) if head else -1

    first = opaque_rows[0] if opaque_rows else None
    check("framing: figure top sits just below the token top (rows 10-24)",
          first is not None and 10 <= first <= 24, f"first opaque row={first}")
    check("framing: headroom rows 0-9 are transparent",
          all(px[x, y][3] == 0 for y in range(10) for x in range(w)))
    check("framing: the whole head is inside (>= 6100 head pixels)", len(head) >= 6100,
          f"head pixels={len(head)}")
    check("framing: head centred (column 140 +- 6)", abs(head_cx - 140) <= 6,
          f"head centre column={head_cx:.1f}")
    check("framing: side follows the figure height (head 92 +- 4 rows)",
          abs(len(head_rows) - 92) <= 4, f"head rows={len(head_rows)}")

    # A figure in the canvas's top-left corner: the window extends past the canvas, and keeps its
    # headroom and centring only if it is not clamped to the canvas.
    corner = Image.new("RGBA", (600, 800), (0, 0, 0, 0))
    corner.paste(HEAD, (60, 0, 140, 100))
    corner.paste(BODY, (0, 100, 200, 800))
    ctok = Image.open(io.BytesIO(T.render_token(corner, T.ROLL20))).convert("RGBA")
    cpx = ctok.load()
    crows = [y for y in range(h) if any(cpx[x, y][3] >= 128 for x in range(w))]
    chead = [x for y in range(h) for x in range(w)
             if cpx[x, y][3] >= 128 and cpx[x, y][1] > 150 and cpx[x, y][0] < 60]
    cfirst = crows[0] if crows else None
    check("framing at the canvas corner: figure top in rows 10-24",
          cfirst is not None and 10 <= cfirst <= 24, f"first opaque row={cfirst}")
    check("framing at the canvas corner: headroom rows 0-9 are transparent",
          all(cpx[x, y][3] == 0 for y in range(10) for x in range(w)))
    ccx = sum(chead) / len(chead) if chead else -1
    check("framing at the canvas corner: head centred (column 140 +- 6)", abs(ccx - 140) <= 6,
          f"head centre column={ccx:.1f}")

    dot = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    dot.putpixel((3, 3), (255, 255, 255, 255))
    try:
        size = Image.open(io.BytesIO(T.render_token(dot, T.ROLL20))).size
        check("framing: a one-pixel figure still renders a token", size == (280, 280), size)
    except Exception as e:
        check("framing: a one-pixel figure still renders a token", False, repr(e))

    try:
        T.render_token(Image.new("RGBA", (64, 64), (0, 0, 0, 0)), T.ROLL20)
        check("framing: an image with no figure is refused", False, "no ValueError")
    except ValueError as e:
        check("framing: an image with no figure is refused", "no figure" in str(e), str(e))


def main():
    print("token export")
    # The fixture must carry alpha: an RGB source is promoted to alpha 255 everywhere, which makes
    # every polarity assertion below vacuously true rather than failing (WI 1636).
    src = Image.new("RGBA", (600, 1080), (0, 0, 0, 0))
    src.paste((200, 40, 40, 255), (150, 120, 450, 980))
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        out = T.export(src, root, "tiefling", ["roll20", "foundry", "foundry_rings"])

        for name, expect_size, expect_fmt in [("roll20",280,"PNG"),("foundry",400,"WEBP"),
                                              ("foundry_rings",512,"WEBP")]:
            im = Image.open(out[name])
            check(f"{name}: {expect_size}x{expect_size}", im.size == (expect_size, expect_size), im.size)
            check(f"{name}: format {expect_fmt}", im.format == expect_fmt, im.format)

        check("ring target meets the 512 floor", Image.open(out["foundry_rings"]).size == (512,512))
        check("no token is written inside masters/",
              all(P.MASTERS_DIR not in Path(p).parts for p in out.values()))

        # no baked border: the outermost ring of pixels must not be a drawn frame. Read on the
        # alpha channel rather than on colour -- with a cut-out fixture the edge is transparent, so
        # comparing edge colour against an opaque centre would fail for the wrong reason.
        #
        # Sampled on the left and right columns only. A border encircles the whole perimeter, so
        # any stretch of it that the subject does not occupy is enough to detect one -- and the
        # bottom row is not such a stretch: the token cuts the figure off at the chest.
        im = Image.open(out["foundry_rings"]).convert("RGBA")
        w, h = im.size
        a = im.getchannel("A")
        sides = [a.getpixel((x, y)) for x in (0, w - 1) for y in range(0, h, 16)]
        check("no baked border in ring mode", all(v == 0 for v in sides),
              f"side alpha sample={[v for v in sides if v != 0][:6]}")

        # WI 1636: polarity. The figure is opaque and the background is not -- a token is drawn
        # over a VTT map, so an inverted one renders as the map showing through a coloured tile.
        for name in ("roll20", "foundry_rings"):
            tok = Image.open(out[name]).convert("RGBA")
            ta = tok.getchannel("A")
            tw, th = tok.size
            corners = [ta.getpixel(c) for c in ((0, 0), (tw-1, 0), (0, th-1), (tw-1, th-1))]
            centre_a = ta.getpixel((tw//2, th//2))
            check(f"{name}: background is transparent", all(v == 0 for v in corners), corners)
            check(f"{name}: figure is opaque", centre_a == 255, centre_a)

        framing_checks()

        try:
            T.export(src, root, "x", ["roll20", "nosuchvtt"])
            check("unknown target is refused by name", False, "no ValueError")
        except ValueError as e:
            check("unknown target is refused by name", "nosuchvtt" in str(e), str(e))

    print()
    if FAILS: print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}"); return 1
    print("all checks passed"); return 0

if __name__ == "__main__":
    sys.exit(main())
