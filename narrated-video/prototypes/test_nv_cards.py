#!/usr/bin/env python3
"""Checks for nv_cards.py. Plain `python3 test_nv_cards.py`."""
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops

import nv_cards as C

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


def ink_box(img, ground):
    """Bounding box of every pixel that differs from `ground`."""
    diff = Image.new("RGB", img.size, ground)
    return ImageChops.difference(img, diff).getbbox()


def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        c = Image.open(C.card("Tank Trucks", "Water, fuel and the weight of both", tmp / "c.png"))
        check("a card is 1920x1080 RGB", (c.size, c.mode) == ((1920, 1080), "RGB"), f"{c.size} {c.mode}")
        box = ink_box(c, C.GROUND)
        check("a card has text, inside the margins", box is not None and box[0] >= C.MARGIN // 2
              and box[2] <= 1920 - C.MARGIN // 2, str(box))
        s = Image.open(C.slate("pz-pump", "The engine-driven pump filling the main tank from a river", 10, 6.0,
                               tmp / "s.png"))
        check("a slate is 1920x1080 RGB", (s.size, s.mode) == ((1920, 1080), "RGB"))
        inner = s.crop((C.MARGIN, 230, 1920 - C.MARGIN, 1080 - 230))
        check("a slate has text in its panel", ink_box(inner, C.GROUND) is not None)
        check("a slate looks unlike a card: its corners are striped, not the card ground",
              s.getpixel((5, 5)) != C.GROUND and len({s.getpixel((x, 5)) for x in range(0, 400, 7)}) > 1)
        try:
            C.card("word " * 120, "", tmp / "long.png")
            check("over-long text refuses", False, "drew it")
        except C.CardError as e:
            check("over-long text refuses", "does not fit" in str(e), str(e))
        check("a refused card writes no file", not (tmp / "long.png").exists())
        m = {"shots": [{"asset": "cards/a.png", "card": {"title": "A", "subtitle": ""}},
                       {"asset": "cards/b.png", "card": {"slate": True, "id": "b", "record": "r", "required": 9,
                                                         "slot": 5.0}},
                       {"asset": "x.png"}]}
        made = C.render_cards(m, tmp)
        check("render_cards draws exactly the cards and slates the manifest names",
              sorted(p.name for p in made) == ["a.png", "b.png"] and (tmp / "cards" / "b.png").is_file())
        check("a slate entry is drawn as a slate, a card entry as a card",
              Image.open(tmp / "cards" / "b.png").getpixel((5, 5)) != C.GROUND
              and Image.open(tmp / "cards" / "a.png").getpixel((5, 5)) == C.GROUND)

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all nv_cards checks passed")


if __name__ == "__main__":
    main()
