"""WI 2850 spike: a contact sheet of every frame in a range, each numbered with its frame index, unlabelled otherwise.

    sheet_every.py OUT.png FRAME.png... [--first 0] [--cols 11] [--width 160]
"""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("frames", type=Path, nargs="+")
    ap.add_argument("--first", type=int, default=0, help="frame index of the first file")
    ap.add_argument("--cols", type=int, default=11)
    ap.add_argument("--width", type=int, default=160)
    a = ap.parse_args()
    first = Image.open(a.frames[0])
    tw, th = a.width, round(first.height * a.width / first.width)
    rows = -(-len(a.frames) // a.cols)
    sheet = Image.new("RGB", (tw * a.cols, th * rows), "white")
    d = ImageDraw.Draw(sheet)
    for n, f in enumerate(a.frames):
        x, y = (n % a.cols) * tw, (n // a.cols) * th
        sheet.paste(Image.open(f).convert("RGB").resize((tw, th), Image.LANCZOS), (x, y))
        d.rectangle((x, y, x + 26, y + 13), fill="black")
        d.text((x + 3, y + 1), str(a.first + n), fill="white")
    sheet.save(a.out)


if __name__ == "__main__":
    main()
