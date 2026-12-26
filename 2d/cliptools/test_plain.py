#!/usr/bin/env python3
"""Checks for plain.py, run with the track's venv:

    2d/cliptools/.venv/bin/python 2d/cliptools/test_plain.py

Each picture is drawn here at eight times its size and scaled down, so the true alpha of every pixel is known.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clipio import ClipError  # noqa: E402
from plain import cut_plain  # noqa: E402

N, S = 256, 8
STEEL = np.array([62, 66, 74], np.float32)
FAILS = 0


def check(name, ok, detail=""):
    global FAILS
    FAILS += not ok
    print(("  ok   " if ok else "  FAIL ") + name, "" if ok else detail)


def mask(draw):
    """The share of each pixel that `draw` covers."""
    im = Image.new("L", (N * S, N * S), 0)
    draw(ImageDraw.Draw(im), lambda *v: [c * S for c in v])
    return np.asarray(im.resize((N, N), Image.BOX), np.float32) / 255


def disc(x, y, r):
    return mask(lambda d, at: d.ellipse(at(x - r, y - r, x + r, y + r), fill=255))


def ground(shade=1.0):
    """Warm white, lighter at the top left (255) than at the bottom right (240)."""
    y, x = np.mgrid[0:N, 0:N] / (2 * (N - 1))
    return (255 - 15 * (x + y))[..., None] * np.array([1, 1, 0.98]) * np.asarray(shade)[..., None]


def over(back, colour, alpha):
    return back + (np.asarray(colour, np.float32) - back) * alpha[..., None]


def picture(a):
    return np.clip(a, 0, 255).round().astype(np.uint8)


def refused(name, cause, rgb, gaps=()):
    try:
        cut_plain(rgb, gaps)
        check(name, False, "not refused")
    except ClipError as e:
        check(name, cause in str(e), str(e))


def on_black(rgba):
    return rgba[..., :3].astype(np.float32) * (rgba[..., 3:] / 255)


def main():
    true = disc(128, 128, 60)
    rgb = picture(over(ground(), STEEL, true))
    out, report = cut_plain(rgb)
    got, edge = out[..., 3] / 255, (true > 0) & (true < 1)
    check("P1 edge alpha is the share covered", np.abs(got - true)[edge].mean() < 0.05, np.abs(got - true)[edge].mean())
    soft = ((got > 0.1) & (got < 0.9))[edge].mean()
    check("P1 and it is soft", soft > 0.5, soft)
    check("P1 inside 1, outside 0", (got[true == 1] == 1).all() and (got[true == 0] == 0).all())
    warm = ground() * np.array([1, 0.95, 0.92 / 0.98]) + np.array([0, 1, 4])
    A = cut_plain(picture(over(warm, STEEL, true)))[0][..., 3] / 255
    check("P1 and so on a warm ground", (A[true == 1] == 1).all() and (A[true == 0] == 0).all(), (A[true == 0] > 0).mean())
    check("P1 the report's shares", report["partial"] > 0 and abs(report["opaque"] - (true == 1).mean()) < 0.01, report)
    rim = on_black(out)[edge].max(0) - STEEL
    check("P2 no edge pixel is lighter than the subject", rim.max() <= 12, rim)
    whole = out[..., 3] == 255
    check("P8 an opaque pixel is the picture's own", (out[whole][:, :3] == rgb[whole]).all() and whole.sum() > 10000)

    cast = 1 - 0.35 * ndimage.gaussian_filter(disc(160, 160, 58), 9)
    out, _ = cut_plain(picture(over(ground(cast), STEEL, true)))
    got = out[..., 3] / 255
    away = ndimage.distance_transform_edt(true == 0) > 2
    check("P3 the shadow is dark enough to matter", (ground(cast) / ground())[away].min() < 0.72)
    check("P3 a cast shadow is clear", (got[away] == 0).all(), got[away].max())
    rim = on_black(out)[edge].max(0) - STEEL
    check("P3 and leaves no light rim", rim.max() <= 20, rim)
    check("P3 with the edge still soft", np.abs(got - true)[edge].mean() < 0.12, np.abs(got - true)[edge].mean())

    hole, spot = disc(105, 128, 16), disc(155, 128, 12)
    holed = picture(over(over(ground(), STEEL, true * (1 - hole)), (255, 255, 252), spot))
    out, _ = cut_plain(holed)
    check("P4 with no point named, a hole and a highlight both stay", (out[..., 3][true == 1] == 255).all())
    out, report = cut_plain(holed, [(105, 128)])
    A = out[..., 3]
    check("P4 the named hole is cleared, whole", (A[hole == 1] == 0).all(), A[hole == 1].max())
    check("P4 and the highlight stays", (A[spot > 0] == 255).all())
    check("P4 and the report names the point", report["gaps"] == [[105, 128]], report)

    sheen = over(ground(), STEEL, mask(lambda d, at: d.rectangle(at(98, 90, 158, 256), fill=255)))
    ramp = 60 + 140 * np.exp(-((np.arange(N) - 128) / 16.0) ** 2)
    sheen[90:, 98:158] = ramp[None, 98:158, None]
    A = cut_plain(picture(sheen))[0][..., 3]
    check("P5 a shiny grey bar is kept down to the frame", (A[93:, 101:155] == 255).all(), (A[93:, 101:155] < 255).sum())
    check("P5 and the ground beside it is clear", (A[:, :95] == 0).all() and (A[:86] == 0).all())
    sheen[253:, 120:136] = ground()[253:, 120:136]
    A = cut_plain(picture(sheen))[0][..., 3]
    check("P5 and so is a highlight that runs off the frame", (A[93:, 101:155] == 255).all(), (A[93:, 101:155] < 255).sum())

    line = np.maximum(true, mask(lambda d, at: d.rectangle(at(126.4, 20, 129.4, 80), fill=255)))
    A = cut_plain(picture(over(ground(), STEEL, line)))[0][..., 3] / 255
    middle = A[22:66, 126:130].max(1)
    check("P6 a line 3 px wide holds", middle.min() > 0.5 and middle.mean() > 0.8, (middle.min(), middle.mean()))

    A = cut_plain(picture(over(rgb.astype(np.float32), STEEL, disc(30, 30, 2))))[0][..., 3]
    check("P7 a speck is cleared", A[20:40, 20:40].max() == 0 and A[128, 128] == 255)
    refused("P7 a picture on a dark ground", "light ground", picture(over(np.full((N, N, 3), 90.0), STEEL, true)))
    refused("P7 an empty picture", "nothing is left", picture(ground()))
    refused("P7 a gap point on a dark pixel", "not on light ground", holed, [(128, 90)])
    refused("P7 a gap point off the picture", "off the picture", holed, [(N, 10)])
    refused("P7 a gap point on open ground", "open ground already", holed, [(5, 5)])
    print("FAILED" if FAILS else "all ok")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
