#!/usr/bin/env python3
"""WI 1607: comparison sheets, full-resolution crops, blind sheets, and the ControlNet edge read.

  python sheets.py <dir-with-out/> <sheets-dir>

Crops are 1:1 pixels of the same box in every arm. Blind sheets carry letters only; the key is written to
blind_key.json beside them, for the reader to be told only after it answers. Needs PIL and numpy.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

OUT = Path(sys.argv[1]) / "out"
SH = Path(sys.argv[2])
SH.mkdir(parents=True, exist_ok=True)
CROPS = {"char": [("face", (166, 120, 666, 620)), ("chest", (216, 640, 616, 1040))],
         "int": [("fire", (40, 180, 440, 580)), ("bar", (820, 120, 1220, 520))]}


def img(name):
    return Image.open(OUT / f"{name}.png").convert("RGB")


def label(im, text):
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 8 * len(text) + 8, 18), fill=(0, 0, 0))
    d.text((4, 3), text, fill=(255, 255, 255))
    return im


def grid(rows, path, gap=6):
    """rows: list of lists of PIL images (already labelled)."""
    w = max(sum(im.width for im in r) + gap * (len(r) - 1) for r in rows)
    h = sum(max(im.height for im in r) for r in rows) + gap * (len(rows) - 1)
    sheet = Image.new("RGB", (w, h), (40, 40, 40))
    y = 0
    for r in rows:
        x = 0
        for im in r:
            sheet.paste(im, (x, y))
            x += im.width + gap
        y += max(im.height for im in r) + gap
    sheet.save(path)


def thumb(im, scale):
    return im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)


def compare(names, labels, fx, path, scale):
    ims = [img(n) for n in names]
    rows = [[label(thumb(im, scale), t) for im, t in zip(ims, labels)]]
    for cname, box in CROPS[fx]:
        rows.append([label(im.crop(box), f"{t} {cname} 1:1") for im, t in zip(ims, labels)])
    grid(rows, path)


def main():
    blind = {}
    letters = "ABCDE"
    order_steps = [(36, 20, 28), (28, 36, 20), (20, 28, 36), (36, 28, 20)]
    k = 0
    for fx, scale in (("char", 0.45), ("int", 0.32)):
        for s in (1, 2):
            names = [f"S{st}_{fx}_s{s}" for st in (20, 28, 36)]
            compare(names, ["20 steps", "28 steps", "36 steps"], fx, SH / f"steps_{fx}_s{s}.png", scale)
            perm = order_steps[k % 4]
            k += 1
            compare([f"S{st}_{fx}_s{s}" for st in perm], list(letters[:3]), fx,
                    SH / f"blind_steps_{fx}_s{s}.png", scale)
            blind[f"blind_steps_{fx}_s{s}"] = {letters[i]: f"{st} steps" for i, st in enumerate(perm)}
    arms = [("B28", "S28"), ("T9", "T9"), ("H35", "H35"), ("H45", "H45"), ("H55", "H55")]
    for fx, seeds, scale in (("char", (1, 2, 3, 4), 0.3), ("int", (1, 2), 0.3)):
        rows = [[label(thumb(img(f"{p}_{fx}_s{s}"), scale), f"{a} seed {s}") for s in seeds] for a, p in arms]
        grid(rows, SH / f"variety_{fx}.png")
        for s in seeds:
            compare([f"{p}_{fx}_s{s}" for _, p in arms], [a for a, _ in arms], fx,
                    SH / f"handoff_{fx}_s{s}.png", scale)
        perm = [3, 0, 4, 1, 2]
        rows = [[label(thumb(img(f"{arms[i][1]}_{fx}_s{s}"), scale), f"{letters[j]} seed {s}") for s in seeds]
                for j, i in enumerate(perm)]
        grid(rows, SH / f"blind_variety_{fx}.png")
        blind[f"blind_variety_{fx}"] = {letters[j]: arms[i][0] for j, i in enumerate(perm)}
    for s in (1, 2):
        compare([f"S28_char_s{s}", f"W16_char_s{s}", f"W03_char_s{s}"],
                ["plain", "(deep crimson:1.6)", "(deep crimson:0.3)"], "char", SH / f"weighting_s{s}.png", 0.45)
    compare(["S20_char_s1", "S20_char_s1_repeat", "T9_char_s1", "T9_char_s1_repeat"],
            ["S20", "S20 repeat", "T9", "T9 repeat"], "char", SH / "repeat_char_s1.png", 0.45)
    (SH / "blind_key.json").write_text(json.dumps(blind, indent=2))

    def edges(name):
        return np.asarray(Image.open(OUT / f"{name}.png").convert("L")) > 127

    def dilate(a, r):
        out = a.copy()
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                out |= np.roll(np.roll(a, dy, 0), dx, 1)
        return out

    ctrl = edges("C_turbo_int_s2_control")
    report = {"control_edge_pixels": int(ctrl.sum())}
    for src in ("C_turbo_int_s2", "C_base10_int_s2", "C_base07_int_s2", "S28_int_s2", "T9_int_s2"):
        e = edges(f"E_{src}")
        report[src] = {"recall_3px": round(float((ctrl & dilate(e, 3)).sum() / ctrl.sum()), 4),
                       "precision_3px": round(float((e & dilate(ctrl, 3)).sum() / max(e.sum(), 1)), 4),
                       "edge_pixels": int(e.sum())}
    (SH / "controlnet_edges.json").write_text(json.dumps(report, indent=2))
    names = ["C_turbo_int_s2_control", "C_turbo_int_s2", "C_base10_int_s2", "C_base07_int_s2", "S28_int_s2", "T9_int_s1"]
    labels = ["control (canny of T9 s1)", "Turbo+CN 1.0", "Base+CN 1.0", "Base+CN 0.7", "Base, no CN", "T9 s1 (source)"]
    grid([[label(thumb(img(n), 0.4), t) for n, t in zip(names[:3], labels[:3])],
          [label(thumb(img(n), 0.4), t) for n, t in zip(names[3:], labels[3:])]], SH / "controlnet_int_s2.png")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
