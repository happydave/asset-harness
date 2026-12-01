#!/usr/bin/env python3
"""WI 2872: determinism against WI 1607, the edge read for every cell against both controls, and the sheets.

  python sheets.py <wi2872-dir> <wi1607-output-dir>

Edge read as WI 1607's sheets.py: canny (ComfyUI's core node, 0.4/0.8) of each output against the control's canny,
recall of control edges within 3 px and precision. Needs PIL and numpy.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

D = Path(sys.argv[1]); OUT = D / "output"; OLD = Path(sys.argv[2]); SH = D / "sheets"
SH.mkdir(exist_ok=True)
CELLS = ["P_turbo_A_s2", "B_s2", "B_s3", "F10_A_s2", "F07_A_s2", "F10_A_s3", "F10_B_s2", "L10_A_s2", "L07_A_s2"]


def arr(p):
    return np.asarray(Image.open(p).convert("RGB")).astype(np.int16)


def edges(p):
    return np.asarray(Image.open(p).convert("L")) > 127


def dilate(a, r=3):
    out = a.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(a, dy, 0), dx, 1)
    return out


def read(ctrl, e):
    return {"recall_3px": round(float((ctrl & dilate(e)).sum() / ctrl.sum()), 4),
            "precision_3px": round(float((e & dilate(ctrl)).sum() / max(e.sum(), 1)), 4)}


rep = {"determinism_vs_wi1607": {}}
for new, old in (("P_turbo_A_s2", "C_turbo_int_s2"), ("B_s2", "S28_int_s2")):
    rep["determinism_vs_wi1607"][new] = round(float(np.abs(arr(OUT / f"{new}.png") - arr(OLD / f"{old}.png")).mean()), 4)
ca, cb = edges(OUT / "F10_A_s2_control.png"), edges(OUT / "F10_B_s2_control.png")
rep["control_edge_pixels"] = {"A": int(ca.sum()), "B": int(cb.sum())}
rep["control_A_vs_wi1607_control"] = bool((ca == edges(OLD / "C_turbo_int_s2_control.png")).all())
for c in CELLS:
    e = edges(OUT / f"E_{c}.png")
    rep[c] = {"edge_pixels": int(e.sum()), "vs_A": read(ca, e), "vs_B": read(cb, e)}
(SH / "edges.json").write_text(json.dumps(rep, indent=2))
print(json.dumps(rep, indent=2))


def lab(im, t):
    d = ImageDraw.Draw(im); d.rectangle((0, 0, 7 * len(t) + 10, 18), fill=(0, 0, 0)); d.text((4, 3), t, fill=(255, 255, 255))
    return im


def tile(name, t, s=0.4):
    im = Image.open(OUT / f"{name}.png").convert("RGB")
    return lab(im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS), t)


def grid(rows, path, gap=6):
    w = max(sum(i.width for i in r) + gap * (len(r) - 1) for r in rows)
    h = sum(max(i.height for i in r) for r in rows) + gap * (len(rows) - 1)
    sh = Image.new("RGB", (w, h), (40, 40, 40)); y = 0
    for r in rows:
        x = 0
        for i in r:
            sh.paste(i, (x, y)); x += i.width + gap
        y += max(i.height for i in r) + gap
    sh.save(path, quality=90)


def r(c, k="vs_A"):
    return f"rA {rep[c]['vs_A']['recall_3px']:.2f} rB {rep[c]['vs_B']['recall_3px']:.2f}"


grid([[tile("F10_A_s2_control", "control A (canny of WI1607 T9 s1)"), tile("P_turbo_A_s2", f"Turbo+TurboCN 1.0 s2 {r('P_turbo_A_s2')}"),
       tile("B_s2", f"Base, no CN s2 {r('B_s2')}")],
      [tile("F10_A_s2", f"Base+full 1.0 A s2 {r('F10_A_s2')}"), tile("F07_A_s2", f"Base+full 0.7 A s2 {r('F07_A_s2')}"),
       tile("L10_A_s2", f"Base+lite 1.0 A s2 {r('L10_A_s2')}")],
      [tile("L07_A_s2", f"Base+lite 0.7 A s2 {r('L07_A_s2')}"), tile("F10_A_s3", f"Base+full 1.0 A s3 {r('F10_A_s3')}"),
       tile("B_s3", f"Base, no CN s3 {r('B_s3')}")],
      [tile("F10_B_s2_control", "control B (canny of WI1607 S28 s1)"), tile("F10_B_s2", f"Base+full 1.0 B s2 {r('F10_B_s2')}"),
       tile("F10_A_s2", f"Base+full 1.0 A s2 {r('F10_A_s2')}")]], SH / "base_controlnet.jpg")
crops = [("F10_A_s2", "full 1.0"), ("F07_A_s2", "full 0.7"), ("L10_A_s2", "lite 1.0"), ("L07_A_s2", "lite 0.7"), ("B_s2", "no CN")]
for box, nm in (((40, 180, 440, 580), "fire"), ((820, 120, 1220, 520), "bar")):
    grid([[lab(Image.open(OUT / f"{c}.png").convert("RGB").crop(box), f"{t} {nm} 1:1") for c, t in crops]], SH / f"crops_{nm}.jpg")
