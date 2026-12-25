#!/usr/bin/env python3
"""Checks for cliptools — plain python, no pytest. Run with the track's venv:

    2d/cliptools/.venv/bin/python 2d/cliptools/test_cliptools.py

Exits 0 when every check passes, 1 otherwise. Fixtures are synthetic and built in a temporary folder.
"""
import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import atlas  # noqa: E402
import cycle  # noqa: E402
import finish  # noqa: E402
import matte  # noqa: E402
import qc  # noqa: E402
import register  # noqa: E402
import safety  # noqa: E402
import still  # noqa: E402
from clipio import ClipError, load_clip, save_frames  # noqa: E402
from safety import (can_write, distinct, folders_exist, lookup_links, may_write, may_write_file,  # noqa: E402
                    may_write_under, spares_reads)
from vendor.comfy_sprite_lab import palette as palettes  # noqa: E402

MAGENTA = (255, 0, 255)
_results = []


def check(name, cond, detail=""):
    _results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}{' - ' + str(detail) if detail else ''}")


def raises(fn, *args, **kw):
    """The refusal message, or None when fn returns or fails some other way (printed, so it can be read)."""
    try:
        fn(*args, **kw)
    except ClipError as e:
        return str(e)
    except Exception as e:  # noqa: BLE001
        print(f"       (raised {type(e).__name__}: {e}, not a refusal)")
    return None


def canvas(w, h, colour=MAGENTA):
    a = np.zeros((h, w, 3), np.uint8); a[:] = colour
    return a


def rgba(w, h):
    return np.zeros((h, w, 4), np.uint8)


def cli(*args):
    return subprocess.run([sys.executable, str(HERE / "cliptools.py"), *map(str, args)], capture_output=True, text=True)


# --- vendored code -------------------------------------------------------------------------------------------------

def test_vendor():
    want = {"LICENSE": "92b0f07a4ba02a62b05d5cad2b1f18504ba1c5e486cf110971c39ada5d5e0aa3",
            "palette.py": "a7dc6b38c00d03fe863bdb27dad5c21ffb6fab515f23e918a347a5d24a959c26",
            "pixelops.py": "c5d21cdb9efaecb577c5aca9f117fdee5268d1f66a2c3352430e7fbf0728f027"}
    for name, sha in want.items():
        got = hashlib.sha256((HERE / "vendor" / "comfy_sprite_lab" / name).read_bytes()).hexdigest()
        check(f"vendor: {name} is byte-identical to d08fffd", got == sha, got[:12])


def test_invariants():
    """Licence invariant: only the standard library, NumPy, SciPy, Pillow and this folder's own modules are imported.
    Notice invariant: the adapted vendored module keeps the MIT copyright line."""
    import ast
    local = {p.stem for p in HERE.glob("*.py")} | {"vendor"}
    allowed = set(sys.stdlib_module_names) | {"numpy", "scipy", "PIL"} | local
    seen, files = set(), 0
    for path in sorted(HERE.rglob("*.py")):
        if ".venv" in path.parts:
            continue
        files += 1
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                seen |= {(a.name.split(".")[0], path.name) for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                seen.add((node.module.split(".")[0], path.name))
    roots = {m for m, _ in seen}
    check("invariant: the import scan read the tool's files and found NumPy", files >= 15 and "numpy" in roots, (files, sorted(roots)))
    bad = sorted((m, f) for m, f in seen if m not in allowed)
    check("invariant: no import outside stdlib, NumPy, SciPy, Pillow and the tool", not bad, bad)
    gait_src = (HERE / "vendor" / "comfy_sprite_lab" / "gait.py").read_text()
    check("invariant: gait.py keeps the MIT copyright notice", "Copyright (c) 2026 themessie" in gait_src
          and "MIT License" in gait_src)


# --- matte ---------------------------------------------------------------------------------------------------------

def test_matte():
    # 1. Two bands
    a = canvas(64, 64)
    yy, xx = np.mgrid[:64, :64]; r = np.hypot(yy - 32, xx - 32)
    a[(r <= 20) & (r > 10)] = (128, 128, 128)
    a[30:34, 30:34] = (170, 110, 160)                 # enclosed in the ring's hole, key excess 50
    a[30:34, 0:4] = (170, 110, 160)                   # touching the left border
    m = matte.matte(a, "magenta", 35, 70, 0)[..., 3]
    hole = (r <= 10); hole[30:34, 30:34] = False
    check("matte 1: the hole's pure magenta is cleared", (m[hole] == 0).all())
    check("matte 1: the enclosed key-leaning patch is kept", (m[30:34, 30:34] == 255).all())
    check("matte 1: the border-connected key-leaning patch is cleared", (m[30:34, 0:4] == 0).all())
    check("matte 1: the ring is kept", (m[(r <= 20) & (r > 10)] == 255).all())

    # 2. Drifted key
    a = canvas(64, 64); a[:, 32:] = (150, 0, 255); a[10:14, :] = (255, 120, 200)
    a[20:44, 24:40] = (128, 128, 128)
    m = matte.matte(a, "magenta", 35, 70, 2)[..., 3]
    fig = np.zeros((64, 64), bool); fig[20:44, 24:40] = True
    check("matte 2: drifted purple and pink background are cleared", (m[~fig] == 0).all())
    check("matte 2: the figure is kept", (m[fig] == 255).all())

    # 3. Despill, magenta
    a = canvas(64, 64); a[16:48, 16:48] = (160, 120, 150); a[17:47, 17:47] = (128, 128, 128)
    a[23, 23] = (160, 120, 150)                       # 6 px inside the figure
    o = matte.matte(a, "magenta", 35, 70, 2)
    check("matte 3: the rim is despilled to (130, 120, 120)", tuple(o[16, 30, :3]) == (130, 120, 120), tuple(o[16, 30, :3]))
    check("matte 3: the rim is kept", o[16, 30, 3] == 255)
    check("matte 3: the interior pixel is unchanged", tuple(o[23, 23, :3]) == (160, 120, 150), tuple(o[23, 23, :3]))

    # 4. Green key
    a = canvas(64, 64, (0, 190, 60)); a[16:48, 16:48] = (100, 130, 90); a[17:47, 17:47] = (128, 128, 128)
    o = matte.matte(a, "green", 35, 70, 2)
    check("matte 4: the green background is cleared", (o[0:16, :, 3] == 0).all())
    check("matte 4: the rim is kept and despilled to (100, 100, 90)",
          o[16, 30, 3] == 255 and tuple(o[16, 30, :3]) == (100, 100, 90), tuple(o[16, 30, :3]))

    # Edge case: a frame the matte clears entirely
    msg = raises(matte.matte, canvas(16, 16), "magenta", 35, 70, 2, "f_0007.png")
    check("matte: a fully cleared frame is refused, naming it", msg is not None and "f_0007.png" in msg, msg)


# --- cycle ---------------------------------------------------------------------------------------------------------

def walker(stride_fn, n_frames, period, w=96, h=96):
    """RGBA frames: a body and two legs of different widths whose centres sit stride/2 either side of the body."""
    out = []
    for t in range(n_frames):
        s = stride_fn(t % period)
        f = rgba(w, h); f[20:60, 40:56] = (90, 90, 90, 255)
        lx = round(48 - s / 2); rx = round(48 + s / 2)
        f[60:84, lx - 2:lx + 2] = (200, 60, 60, 255)  # left leg, 4 px
        f[60:84, rx - 3:rx + 3] = (60, 60, 200, 255)  # right leg, 6 px
        out.append(f)
    return out


def test_cycle():
    f1 = walker(lambda k: 12 * math.sin(2 * math.pi * k / 12), 33, 12)
    rep = cycle.pick(f1, 8, True, "side")
    check("cycle 1: P = 12, not the half period 6 or the double 24", rep["period"] == 12, rep["period"])

    f2 = walker(lambda k: 4 + 12 * math.sin(2 * math.pi * (k - 2) / 12), 33, 12)
    rep = cycle.pick(f2, 6, True, "side")
    check("cycle 2: the first pick is the stride peak, frame 5", rep["picks"][0] == 5, rep["picks"])
    check("cycle 2: picks step by 2", rep["picks"] == [5, 7, 9, 11, 13, 15], rep["picks"])

    f3 = []
    for t in range(20):
        f = rgba(100, 80); x, y = (t % 5) * 20, (t // 5) * 20
        f[y + 2:y + 18, x + 2:x + 18] = (128, 128, 128, 255); f3.append(f)
    rep = cycle.pick(f3, 8, True, "side")
    check("cycle 3: no repeat falls back", rep["fell_back"] is True, rep.get("reason"))
    check("cycle 3: fallback indices 0, 2, 5, 7, 10, 12, 14, 17", rep["picks"] == [0, 2, 5, 7, 10, 12, 14, 17], rep["picks"])

    rep = cycle.pick(f1[:25], 4, False, "side")
    check("cycle 4: one-shot picks 0, 6, 12, 18", rep["picks"] == [0, 6, 12, 18], rep["picks"])

    f5 = walker(lambda k: 4 + 40 * math.sin(2 * math.pi * (k - 13) / 20), 33, 20)    # 40, not 12: one peak after rounding
    rep = cycle.pick(f5, 4, True, "side")
    check("cycle 5: P = 20", rep["period"] == 20, rep["period"])
    check("cycle 5: picks 18, 23, 28, 13 (33 wraps back a cycle)", rep["picks"] == [18, 23, 28, 13], rep["picks"])

    rep = cycle.pick(f1[:5], 8, True, "side")
    check("cycle: a clip too short for any period falls back", rep["fell_back"] is True and rep["picks"] == [0, 0, 1, 2, 2, 2, 3, 4],
          rep["picks"])

    # A 21.33-frame stride repeats exactly only every 64 frames; the search takes 64, a given period overrides it.
    f6 = walker(lambda k: 24 * math.sin(2 * math.pi * 3 * k / 64), 81, 64)
    rep = cycle.pick(f6, 8, True, "side")
    check("cycle 6: the search takes the exact repeat, 64", rep["period"] == 64 and "period_given" not in rep, rep["period"])
    rep = cycle.pick(f6, 8, True, "side", 21)
    spread = [cycle.SIGNALS["side"](f[..., 3] > 0) for f in f6[:21]]
    start = max(range(21), key=lambda t: spread[t])
    want = [start + round(i * 21 / 8) - (81 if start + round(i * 21 / 8) >= 81 else 0) for i in range(8)]
    check("cycle 6: a given period 21 is used, picks from its stride peak", rep["period"] == 21 and rep["picks"] == want
          and rep.get("period_given") is True and rep["fell_back"] is False, (rep["period"], rep["picks"], want))
    for p, ok in ((3, False), (4, True), (64, True), (65, False)):
        msg = raises(cycle.pick, f6, 8, True, "side", p)
        check(f"cycle 6: given period {p} is {'accepted' if ok else 'refused, naming 4-64'}",
              (msg is None and cycle.pick(f6, 8, True, "side", p)["period"] == p) if ok
              else (msg is not None and "4-64" in msg and "81-frame" in msg), msg)
    msg = raises(cycle.pick, f6, 8, False, "side", 21)
    check("cycle 6: a given period on a one-shot is refused", msg is not None and "one-shot" in msg, msg)
    msg = raises(cycle.pick, f6[:5], 8, True, "side", 4)
    check("cycle 6: a 5-frame clip has no period to give", msg is not None and "5-frame" in msg and "empty" in msg, msg)
    rep = cycle.pick(f6[:6], 8, True, "side", 4)
    check("cycle 6: a 6-frame clip takes period 4 (range 4-4)", rep["period"] == 4, rep["period"])


# --- register ------------------------------------------------------------------------------------------------------

def figure64(dx=0, dy=0, body_bottom=47, size=64):
    f = rgba(size, size)
    f[10 + dy:18 + dy, 28 + dx:36 + dx] = (220, 180, 150, 255)
    f[18 + dy:body_bottom + 1 + dy, 26 + dx:38 + dx] = (60, 90, 160, 255)
    return f


def fig_bbox(f):
    return register.bbox(f[..., 3])


def test_register(tmp):
    anchor_path = tmp / "anchor" / "anchor.png"; anchor_path.parent.mkdir()
    anchor = figure64(); Image.fromarray(anchor).save(anchor_path)
    prof = register.build_profile(anchor, anchor_path, 38, "magenta")
    check("register: profile scale 1 for target 38", prof["scale"] == 1.0, prof["scale"])

    out, rep = register.register(figure64(5, 3), prof, "foot", 4)
    check("register 1: k-centroid shift snaps (-5, -3) to (-4, -4)", rep["shift"] == [-4, -4], rep["shift"])
    check("register 1: figure sits (+1, -1) from the anchor", fig_bbox(out) == (27, 9, 38, 46), fig_bbox(out))
    out, rep = register.register(figure64(5, 3), prof, "foot", 1)
    check("register 1: smooth shift (-5, -3) matches the anchor", rep["shift"] == [-5, -3] and (out == anchor).all(), rep["shift"])

    short = figure64(body_bottom=43)
    _, rh = register.register(short, prof, "head", 1)
    _, rf = register.register(short, prof, "foot", 1)
    check("register 2: head mode shifts (0, 0)", rh["shift"] == [0, 0], rh["shift"])
    check("register 2: foot mode shifts (0, +4)", rf["shift"] == [0, 4], rf["shift"])

    big = rgba(128, 128); big[63:71, 60:68] = (220, 180, 150, 255); big[71:101, 58:70] = (60, 90, 160, 255)
    big_path = tmp / "anchor" / "big.png"; Image.fromarray(big).save(big_path)
    prof2 = register.build_profile(big, big_path, 76, "magenta")
    zoom = np.asarray(Image.fromarray(big).resize((141, 141), Image.NEAREST))[6:134, 6:134].copy()   # about 1.1x
    zb = fig_bbox(zoom); zh = zb[3] - zb[1] + 1
    out, rep = register.register(zoom, prof2, "foot", 1)
    b = fig_bbox(out); oh = b[3] - b[1] + 1
    check("register 3: canvas stays 128x128", out.shape[:2] == (128, 128))
    check("register 3: height is 2 x the zoomed frame's own (one scale, not per frame)", abs(oh - 2 * zh) <= 1,
          f"zoomed {zh}, registered {oh}")
    check("register 3: bottom row stays at y 100", b[3] == 100, b)

    prof_path = tmp / "anchor_profile.json"; register.save_profile(prof, prof_path)
    s1 = register.load_profile(prof_path)["scale"]; s2 = register.load_profile(prof_path)["scale"]
    check("register 4: a saved profile gives both clips the same scale", s1 == s2 == prof["scale"])

    prof4 = register.build_profile(anchor, anchor_path, 152, "magenta")
    msg = raises(register.register, figure64(), prof4, "foot", 1, "f_0003.png")
    over = None
    if msg:
        try:
            over = int(msg.split(" by ")[1].split()[0])
        except (IndexError, ValueError):
            pass
    check("register 5: past the canvas is refused on the top side", msg is not None and "top side" in msg and "f_0003.png" in msg, msg)
    check("register 5: overshoot is 101 px (+-4)", over is not None and abs(over - 101) <= 4, over)
    top = register.placement(figure64(), prof4, "foot", 1)["over"]
    check("register 5: placement gives the refused top overhang", over is not None and math.ceil(top["top"]) == over
          and max(top, key=top.get) == "top", top)
    fit = register.placement(figure64(5, 3), prof, "foot", 1)["over"]
    check("register 1: placement of an accepted frame is on the canvas on every side", max(fit.values()) <= 0, fit)

    check("register: halves round away from zero", (register.snap(-2, 4), register.snap(2, 4), register.snap(-0.5, 1))
          == (-4, 4, -1), (register.snap(-2, 4), register.snap(2, 4), register.snap(-0.5, 1)))

    msg = raises(register.load_profile, prof_path, "green")
    check("register: a profile for another key is refused", msg is not None and "key" in msg, msg)
    msg = raises(register.register, figure64(size=48)[:48, :48], prof, "foot", 1, "small.png")
    check("register: a frame of another working size is refused", msg is not None and "working size" in msg, msg)


def test_register_band(tmp):
    """A frame's shift is worked out over a band of 3% of the anchor's height, whatever its own height. Figures are 50 rows
    (band 1.5, 2 rows) and 49 (1.47, 1 row); the toe, or the plume, is only in the band's second row."""
    import cliptools
    blue = (60, 90, 160, 255)

    def foot(cut=0, dx=0, dy=0):
        f = rgba(96, 96); f[10 + cut + dy:60 + dy, 30 + dx:40 + dx] = blue; f[58 + dy, 40 + dx:60 + dx] = blue
        return f

    def head(cut=0):
        f = rgba(96, 96); f[10:60 - cut, 30:40] = blue; f[11, 40:60] = blue
        return f

    path = tmp / "band" / "anchor.png"; path.parent.mkdir()
    for mode, fig in (("foot", foot), ("head", head)):
        own = [register.pivot(fig(c)[..., 3], mode)[0] for c in (0, 1)]
        check(f"band: the {mode} fixture's own bands put the pivots 2 px or more apart", abs(own[0] - own[1]) >= 2, own)
        Image.fromarray(fig()).save(path)
        prof = register.build_profile(fig(), path, 25, "magenta")      # 3% of 25 is 1 row, not the anchor's 2
        shifts = [register.register(fig(c), prof, mode, 1)[1]["shift"] for c in (0, 1)]
        check(f"band: {mode} mode, a row lost at the other end leaves the shift at (0, 0)", shifts == [[0, 0], [0, 0]], shifts)

    Image.fromarray(foot()).save(path)
    prof = register.build_profile(foot(), path, 25, "magenta")
    moved = register.register(foot(1, 5, 3), prof, "foot", 1)[1]["shift"]
    check("band: the 49-row figure moved by (5, 3) is shifted (-5, -3)", moved == [-5, -3], moved)

    small = register.build_profile(foot(), path, 13, "magenta")       # scale 0.26
    sides = [fig_bbox(register.register(foot(c), small, "foot", 1)[0])[::2] for c in (0, 1)]
    check("band: at a small scale the two figures land on the same columns", sides[0] == sides[1], sides)

    b = fig_bbox(register.register(foot(1), small, "foot", 1)[0])
    over = register.placement(foot(1), small, "foot", 1)["over"]
    edges = (-over["left"], 96 + over["right"])
    check("band: the overhang is worked out from where the figure is drawn", abs(edges[0] - b[0]) < 1
          and abs(edges[1] - (b[2] + 1)) < 1, (edges, b))

    for col, gap, want in ((45, 0.5, 35.0), (46, 0.55, 35.55)):      # one toe pixel: the anchor-band pivot is 35 + gap
        f = foot(1); f[58, 40:60] = 0; f[58, col] = blue
        x = register.placement(f, prof, "foot", 1)["pivot"][0]
        check(f"band: pivots {gap} px apart, the frame is scaled about {want}", abs(x - want) < 0.01, x)

    f = foot(1); f[58, 41:60] = 0                     # a toe one pixel wide: the two bands' pivots are 0.26 px apart
    own, anchors = register.pivot(f[..., 3], "foot"), register.pivot(f[..., 3], "foot", 2)
    out, rep = register.register(f, prof, "foot", 1)
    check("band: pivots within half a pixel leave the frame scaled about its own", 0 < abs(own[0] - anchors[0]) < 0.5
          and rep["pivot"] == list(own) and (out == register._scale_about(f, prof["scale"], *own, *rep["shift"])).all(),
          (rep["pivot"], own, anchors))

    register.save_profile(prof, tmp / "band.json")
    loaded = register.load_profile(tmp / "band.json")
    got = register.register(foot(1), loaded, "foot", 1)[1]["shift"]
    check("band: a saved profile gives the same shift", got == [0, 0], got)
    check("band: a profile has the fields it always had", list(loaded) == ["anchor", "anchor_sha256", "key", "working_size",
          "bbox", "target_height", "scale", "foot", "head"], list(loaded))

    # At scale 1 the toe ends 3 px from the right edge, and the frame's own band would shift it 8 px right.
    near = lambda cut: foot(cut, 33)
    Image.fromarray(near(0)).save(path)
    prof = register.build_profile(near(0), path, 50, "magenta")
    msg = cliptools._canvas_refusal([near(1)], ["f.png"], prof, "foot", 1, 0, False)
    check("band: the canvas refusal uses the anchor's band", msg is None, msg)

    # 20 px left of the anchor's place, with a pixel at column 95: it goes 20 px over, or 28 px by the frame's own band.
    far = foot(1, 13); far[30, 95] = blue
    msg = cliptools._canvas_refusal([far], ["f.png"], prof, "foot", 1, 0, False)
    check("band: the margin hint uses the anchor's band", msg is not None and "--margin 20 widens" in msg, msg)

    for mode, row in (("foot", 0), ("head", 95)):
        one = rgba(96, 96); one[row, 20:30] = blue
        dx = register.placement(one, prof, mode, 1)["shift"][0]
        check(f"band: a one-row figure on row {row} is shifted from its centre in {mode} mode",
              dx == register.snap(prof[mode][0] - 25, 1), dx)
    msg = raises(register.placement, rgba(96, 96), prof, "foot", 1)
    check("band: a frame with no opaque pixel is refused", msg == "no opaque pixel to anchor on", msg)


# --- finish --------------------------------------------------------------------------------------------------------

def test_finish():
    f = rgba(14, 14); f[2:12, 2:12, 3] = 255; f[..., :3] = 128
    check("finish 1: erode 1 turns 10x10 into 8x8", int((finish.erode(f, 1)[..., 3] > 0).sum()) == 64)
    check("finish 1: erode 0 keeps 10x10", int((finish.erode(f, 0)[..., 3] > 0).sum()) == 100)
    g = f.copy(); g[7, 7, 3] = 0                      # the square's (5, 5)
    check("finish 1: a hole leaves 59 with 4-adjacent erosion", int((finish.erode(g, 1)[..., 3] > 0).sum()) == 59,
          int((finish.erode(g, 1)[..., 3] > 0).sum()))

    edge = rgba(10, 10); edge[..., 3] = 255
    check("finish 1: the frame edge counts as transparent", int((finish.erode(edge, 1)[..., 3] > 0).sum()) == 64)
    thin = rgba(64, 64); thin[8:56, 32:40] = (128, 128, 128, 255)    # one k-centroid block wide: 1 px at the final scale
    check("finish: the one-block figure survives the re-key", (finish.finish(thin, "magenta", 35, 70, "kcentroid", 8, None, 0)[..., 3] > 0).any())
    msg = raises(finish.finish, thin, "magenta", 35, 70, "kcentroid", 8, None, 1, "f_0009.png")
    check("finish: a figure erosion empties is refused, naming the frame", msg is not None and "f_0009.png" in msg
          and "after erode 1" in msg, msg)

    reg = rgba(64, 64); reg[16:48, 16:40] = (128, 128, 128, 255)
    out = finish.finish(reg, "magenta", 35, 70, "kcentroid", f=8, erode_px=0)
    op = out[..., 3] > 0
    check("finish 2: no opaque output pixel keeps a tight key excess", (matte.key_excess(out, "magenta")[op] < 70).all())
    check("finish 2: background is cleared and the figure kept", int(op.sum()) == 4 * 3 and (out[2:6, 2:5, 3] == 255).all(),
          int(op.sum()))
    msg = raises(finish.downscale, np.zeros((60, 64, 3), np.uint8), "kcentroid", 8, None, "f_0001.png")
    check("finish: k-centroid on a size not divisible by f is refused", msg is not None and "60" in msg and "8" in msg, msg)

    c1 = rgba(8, 8); c1[2:6, 2:6] = (200, 30, 30, 255)
    c2 = rgba(8, 8); c2[2:6, 2:6] = (204, 31, 29, 255)
    pal = finish.build_palette([[c1], [c2]], 32, 0.04)
    a1, a2 = finish.assign([c1], pal)[0], finish.assign([c2], pal)[0]
    used = {tuple(p) for p in np.concatenate([a1[..., :3][a1[..., 3] > 0], a2[..., :3][a2[..., 3] > 0]])}
    check("finish 3: two near reds merge into one palette colour", len(pal) == 1 and len(used) == 1, (len(pal), used))
    check("finish 3: every opaque pixel is a palette colour", used <= {tuple(p) for p in pal})

    gp = np.array([[100, 100, 100], [104, 104, 104]], np.uint8)
    h0 = rgba(2, 2); h0[..., 3] = 255; h0[..., :3] = 100
    h1 = h0.copy(); h1[..., :3] = 103                 # nearer the lighter shade, within the hold of the darker
    held = finish.assign([h0, h1], gp, 0.02)[1]; free = finish.assign([h0, h1], gp, 0.0)[1]
    check("finish: the temporal hold keeps the previous shade", tuple(held[0, 0, :3]) == (100, 100, 100)
          and tuple(free[0, 0, :3]) == (104, 104, 104), (tuple(held[0, 0, :3]), tuple(free[0, 0, :3])))


# --- atlas ---------------------------------------------------------------------------------------------------------

def test_atlas(tmp):
    rows = []
    for r in range(2):
        row = []
        for c in range(3):
            f = rgba(16, 24); f[4:20, 4:12] = ((40 * (r * 3 + c)) % 256, 100, 50, 255); row.append(f)
        rows.append(row)
    d = atlas.build(rows, ["walk", "idle"], tmp / "atlas", "test", 10)
    sheet = Image.open(tmp / "atlas" / "test.png")
    check("atlas 1: sheet is 48x48", sheet.size == (48, 48), sheet.size)
    fr = d["frames"]["idle_2"]["frame"]
    check("atlas 1: row 1, column 2 is at x 32, y 24", (fr["x"], fr["y"]) == (32, 24), fr)
    check("atlas 1: every duration is 100", all(v["duration"] == 100 for v in d["frames"].values()))
    tags = [(t["from"], t["to"]) for t in d["meta"]["frameTags"]]
    check("atlas 1: frameTags 0-2 and 3-5", tags == [(0, 2), (3, 5)], tags)
    check("atlas 1: build_atlas.py's frame and meta keys",
          set(d["frames"]["walk_0"]) >= {"frame", "rotated", "trimmed", "spriteSourceSize", "sourceSize"}
          and set(d["meta"]) >= {"app", "image", "format", "size", "scale"})

    colours = [rows[r][c][6, 6, :3] for r in range(2) for c in range(3)]
    pal = np.array(colours, np.uint8)
    atlas.build(rows, ["walk", "idle"], tmp / "atlas2", "test", 10, pal)
    check("atlas 2: the indexed PNG and palette strip are written", (tmp / "atlas2" / "test_indexed.png").is_file()
          and (tmp / "atlas2" / "test_palette.png").is_file())
    if not (tmp / "atlas2" / "test_indexed.png").is_file():
        return
    idx = np.asarray(Image.open(tmp / "atlas2" / "test_indexed.png"))
    sh = np.asarray(Image.open(tmp / "atlas2" / "test.png"))
    ok_t = (idx[sh[..., 3] == 0] == 0).all()
    ok_c = all((idx[(sh[..., :3] == pal[i]).all(-1) & (sh[..., 3] > 0)] == i + 1).all() for i in range(len(pal)))
    check("atlas 2: index 0 exactly where alpha is 0", ok_t and (idx[sh[..., 3] > 0] > 0).all())
    check("atlas 2: palette entry i decodes to index i + 1", ok_c)

    msg = raises(atlas.build, rows, ["frames", "frames"], tmp / "atlas3", "test", 10)
    check("atlas: repeated row names are refused, naming them", msg is not None and "frames" in msg, msg)
    msg = raises(atlas.build, rows, ["walk"], tmp / "atlas4", "test", 10)
    check("atlas: a row-name count other than the clip count is refused", msg is not None and "1 row names for 2" in msg,
          msg)


# --- qc ------------------------------------------------------------------------------------------------------------

def test_qc(tmp):
    A, B, C = (10, 10, 10), (200, 10, 10), (10, 200, 10)
    fr = [rgba(10, 10) for _ in range(3)]
    for f in fr:
        f[..., 3] = 255; f[..., :3] = (90, 90, 90)
    for i in range(5):
        fr[0][0, i, :3], fr[1][0, i, :3], fr[2][0, i, :3] = A, B, A
        fr[0][1, i, :3], fr[1][1, i, :3], fr[2][1, i, :3] = A, B, C
    rl = qc.flicker(fr, True); ro = qc.flicker(fr, False)
    check("qc 1: loop flicker is 5/300", abs(rl["value"] - 5 / 300) < 1e-4, rl["value"])
    check("qc 1: one-shot flicker is 5/100", abs(ro["value"] - 0.05) < 1e-4, ro["value"])
    tl = [(d["start"], d["blinks"], d["opaque"]) for d in rl.get("per_triple", [])]
    to = [(d["start"], d["blinks"], d["opaque"]) for d in ro.get("per_triple", [])]
    check("qc 1: flicker reports each triple's blinks and opaque pixels", tl == [(0, 5, 100), (1, 0, 100), (2, 0, 100)]
          and to == [(0, 5, 100)] and rl["frames"] == 3 and rl["opaque_pixels"] == 300, (tl, to))

    many = rgba(20, 15); many[..., 3] = 255
    many[..., 0] = np.arange(300).reshape(15, 20) % 256; many[..., 1] = np.arange(300).reshape(15, 20) // 256
    r = qc.flicker([many, many, many], True)
    check("qc 2: flicker on 300 distinct colours is not applicable", r["value"] is None and "not applicable" in r["status"], r["status"])

    anc = rgba(10, 10); anc[..., 3] = 255; anc[:, :5, :3] = (200, 30, 30); anc[:, 5:, :3] = (30, 30, 200)
    f = rgba(10, 10); f[..., 3] = 255; f[..., :3] = (205, 32, 30)
    f[8, :, :3] = (200, 30, 30); f[9, :, :3] = (30, 200, 30)
    r = qc.absent_colours([f], anc, 0.08)
    check("qc 3: colours absent from the anchor: 0.10", abs(r["value"] - 0.10) < 1e-9, r["value"])
    check("qc 3: the per-frame shares behind it", r.get("per_frame") == [r["value"]] and r["opaque_pixels"] == 100,
          r.get("per_frame"))

    def col(h):
        g = rgba(20, 70); g[70 - h:70, 5:15] = (128, 128, 128, 255); return g
    c1 = [50, 52, 54, 52, 50, 48, 46, 48]; c2 = [53, 55, 57, 55, 53, 51, 49, 51]
    r = qc.wobble([col(h) for h in c1 + c2], 8)
    check("qc 4: wobble 0.0652 one cycle apart", abs(r["value"] - 0.0652) < 1e-3, r["value"])
    pairs = r.get("per_pair", [])
    check("qc 4: the per-pair ratios and per-frame heights behind it", len(pairs) == 8 and max(pairs) == r["value"]
          and r.get("per_frame_height") == c1 + c2, pairs)
    r0 = qc.wobble([col(h) for h in c1 + c1], 8)
    check("qc 4: wobble 0 on two equal cycles", r0["value"] == 0, r0["value"])
    rr = qc.wobble([col(h) for h in c1 + c1], None)
    check("qc 4: without a period, the range 0.16", abs(rr["value"] - 0.16) < 1e-9, rr["value"])
    try:
        rn = qc.wobble([col(h) for h in c1], 8)
    except Exception as e:  # noqa: BLE001
        rn = {"value": None, "status": f"raised {type(e).__name__}"}
    check("qc 4: one cycle with P = 8 is not measured", rn["value"] is None and "not measured" in rn["status"], rn["status"])

    frames = []
    for t in range(5):
        g = rgba(160, 120)
        g[10:107, 20:40] = (128, 128, 128, 255)           # body, rows 10-106; ground row 109
        x = 40 + 2 * t; g[107:110, x:x + 10] = (50, 50, 50, 255)
        x2 = 60 + 10 * t; g[97:100, x2:x2 + 10] = (50, 50, 50, 255)
        frames.append(g)
    r = qc.foot_slide(frames)
    check("qc 5: 4 matched contact pairs", r["matched_pairs"] == 4, r["matched_pairs"])
    check("qc 5: mean |dx| 0.02 and signed +0.02", r["value"] is not None and abs(r["value"] - 0.02) < 1e-9
          and abs(r["signed_mean"] - 0.02) < 1e-9, (r.get("value"), r.get("signed_mean")))
    check("qc 5: the per-pair drifts and per-frame contacts behind it",
          r.get("per_pair") is not None and np.allclose(r["per_pair"], [0.02] * 4)
          and r.get("contacts_per_frame") == [1] * 5, (r.get("per_pair"), r.get("contacts_per_frame")))   # raised foot out

    jump = []
    for t in range(2):
        g = rgba(160, 120); g[10:107, 20:40] = (128, 128, 128, 255)
        x = 40 + 40 * t; g[107:110, x:x + 10] = (50, 50, 50, 255); jump.append(g)
    r = qc.foot_slide(jump)
    check("qc 5: a contact 40 px away (over a quarter height) is not matched", r["matched_pairs"] == 0
          and "not measured" in r["status"], r["status"])

    msg = raises(qc.check_frames, [])
    check("qc 6: no frames is refused", msg is not None, msg)
    msg = raises(qc.check_frames, [rgba(4, 4) + 255, rgba(5, 4) + 255], ["a.png", "b.png"])
    check("qc 6: frames of different sizes are refused, naming the frame", msg is not None and "b.png" in msg, msg)
    full = rgba(4, 4); full[..., 3] = 255
    msg = raises(qc.check_frames, [full, rgba(4, 4)], ["a.png", "b.png"])
    check("qc 6: an all-transparent frame is refused, naming it", msg is not None and "b.png" in msg, msg)
    empty = tmp / "empty"; empty.mkdir()
    (empty / "notes.txt").write_text("not a frame")
    msg = raises(load_clip, empty)
    check("qc 6: a folder with no PNG is refused", msg is not None and "no PNG" in msg, msg)

    mixed = tmp / "mixed"; mixed.mkdir()
    for k in (10, 2, 1):
        g = rgba(4, 4); g[..., 3] = 255; g[..., 0] = k; Image.fromarray(g).save(mixed / f"f_{k}.png")
    (mixed / "notes.txt").write_text("not a frame")
    try:
        paths, fr = load_clip(mixed); got = ([p.name for p in paths], [int(f[0, 0, 0]) for f in fr])
    except Exception as e:  # noqa: BLE001
        got = f"raised {type(e).__name__}: {e}"
    check("clip folder: natural order (f_2 before f_10), other files ignored",
          got == (["f_1.png", "f_2.png", "f_10.png"], [1, 2, 10]), got)


# --- CLI and output safety -----------------------------------------------------------------------------------------

def test_safety(tmp):
    inp = tmp / "clip"; inp.mkdir(); anc = tmp / "anchors"; anc.mkdir()
    (tmp / "link").symlink_to(inp)
    prot = [inp, anc]
    check("safety 1: output equal to the input is refused", not may_write(inp, prot)[0])
    check("safety 1: output inside the input is refused", not may_write(inp / "out", prot)[0])
    check("safety 1: a symlink to the input is refused", not may_write(tmp / "link", prot)[0])
    check("safety 1: output inside the anchor's folder is refused", not may_write(anc / "out", prot)[0])
    check("safety 1: the input's parent is refused", not may_write(tmp, prot)[0])
    check("safety 1: a sibling folder is allowed", may_write(tmp / "out", prot)[0])
    (inp / "f_0.png").write_bytes(b"frame"); (tmp / "side").mkdir()
    (tmp / "side" / "p.json").symlink_to(inp / "f_0.png")
    check("safety 1: a named file symlinked into the input is refused", not may_write(tmp / "side" / "p.json", prot)[0])
    check("safety 1: a named file in the input's parent is allowed", may_write(tmp / "palette.json", prot)[0])


def test_write_paths(tmp):
    """Each path written under the output folder is checked, so a link left there cannot lead a write out of it."""
    import os
    tmp = tmp / "paths"; tmp.mkdir()
    clip = tmp / "clip"; clip.mkdir(); (clip / "f_0.png").write_bytes(b"frame")
    anc = tmp / "anchors"; anc.mkdir(); else_ = tmp / "elsewhere"; else_.mkdir()
    prot = [clip, anc]

    def refused(name, out, targets, needle):
        ok, reason = may_write_under(out, targets, prot)
        check(name, not ok and needle in reason, reason)

    o1 = tmp / "o1"; o1.mkdir(); (o1 / "frames").symlink_to(clip)
    refused("paths 1: a folder link into the input is refused", o1, [o1 / "frames"], "frames")
    refused("paths 1: a file under a folder link into the input is refused", o1, [o1 / "frames" / "00_f_1.png"],
            "00_f_1.png")
    o2 = tmp / "o2"; o2.mkdir(); (o2 / "f_0.png").symlink_to(clip / "f_0.png")
    refused("paths 2: a file link into the input is refused", o2, [o2 / "f_0.png"], "f_0.png")
    o3 = tmp / "o3"; o3.mkdir(); (o3 / "frames").symlink_to(else_)
    refused("paths 3: a link out to an unprotected folder is refused as outside", o3, [o3 / "frames" / "a.png"],
            "outside the output folder")
    o4 = tmp / "o4"; o4.mkdir(); (o4 / "frames").symlink_to(else_ / "missing")
    refused("paths 4: a dangling link out is refused", o4, [o4 / "frames"], "outside the output folder")
    o5 = tmp / "o5"
    refused("paths 5: a name with .. into the input is refused", o5, [o5 / ".." / "clip" / "x.png"], "x.png")
    refused("paths 5: a name with .. into an unprotected folder is refused", o5, [o5 / ".." / "elsewhere" / "x.png"],
            "outside the output folder")
    o6 = tmp / "o6"; o6.mkdir(); os.link(clip / "f_0.png", o6 / "f_0.png")
    refused("paths 6: a hard link to an input frame is refused", o6, [o6 / "f_0.png"], "hard links")
    o6b = tmp / "o6b"; o6b.mkdir(); os.link(clip / "f_0.png", o6b / "q.png"); (o6b / "p.png").symlink_to(o6b / "q.png")
    refused("paths 6b: a symlink to a hard-linked file is refused", o6b, [o6b / "p.png"], "hard links")
    o7 = tmp / "o7"; o7.mkdir(); (o7 / "a").symlink_to(o7 / "b"); (o7 / "b").symlink_to(o7 / "a")
    try:
        ok, reason = may_write_under(o7, [o7 / "a" / "x.png"], prot)
        check("paths 7: a symlink loop is refused, not raised", not ok and "cannot be resolved" in reason, reason)
    except Exception as e:  # noqa: BLE001
        check("paths 7: a symlink loop is refused, not raised", False, f"raised {type(e).__name__}: {e}")
    o8 = tmp / "o8"; (o8 / "frames").mkdir(parents=True); (o8 / "frames" / "00_f_1.png").write_bytes(b"old")
    (o8 / "inner").symlink_to(o8 / "frames")
    ok, reason = may_write_under(o8, [o8 / "frames", o8 / "frames" / "00_f_1.png", o8 / "new.json", o8 / "inner" / "x.png"],
                                 prot, makes=[o8 / "frames"])
    check("paths 8: new paths, an existing subfolder and file, and a link inside the folder are allowed", ok, reason)
    refused("paths 9: an output folder that is the input is refused", clip, [clip / "x.png"], "is the protected folder")
    refused("paths 10b: an absolute name is refused as outside", o8, [o8 / str(else_ / "x.png")], "outside the output folder")
    (o8 / "self").symlink_to(o8)
    refused("paths: a link to the output folder itself is refused", o8, [o8 / "self"], "outside the output folder")
    os.link(clip / "f_0.png", tmp / "p.json")
    check("paths 10: a named file hard-linked to an input frame is refused", not may_write(tmp / "p.json", prot)[0])
    try:
        ok, reason = may_write(o7 / "a", prot)
        check("paths 10: a named file on a symlink loop is refused", not ok and "cannot be resolved" in reason, reason)
    except Exception as e:  # noqa: BLE001
        check("paths 10: a named file on a symlink loop is refused", False, f"raised {type(e).__name__}: {e}")


def test_read_paths(tmp):
    """A path about to be written that a file the command read resolves to is refused."""
    tmp = tmp / "reads"; tmp.mkdir()
    clip = tmp / "clip"; clip.mkdir(); anc = tmp / "anchors"; anc.mkdir(); else_ = tmp / "elsewhere"; else_.mkdir()
    prot = [clip, anc]

    def refused(name, out, targets, reads, needle):
        ok, reason = may_write_under(out, targets, prot, reads)
        check(name, not ok and needle in reason, reason)

    o1 = tmp / "o1"; o1.mkdir(); (o1 / "f_0.png").write_bytes(b"only copy"); (clip / "f_0.png").symlink_to(o1 / "f_0.png")
    refused("reads 1: a frame linked to a path written is refused", o1, [o1 / "f_0.png"], [clip / "f_0.png"],
            "f_0.png it reads")
    c2 = tmp / "c2"; c2.mkdir(); o2 = tmp / "o2"; o2.mkdir(); (o2 / "f_1.png").write_bytes(b"only copy")
    (c2 / "f_0.png").symlink_to(o2 / "f_1.png"); (c2 / "f_1.png").write_bytes(b"frame")
    refused("reads 2: a frame linked to another name written is refused", o2, [o2 / "f_0.png", o2 / "f_1.png"],
            [c2 / "f_0.png", c2 / "f_1.png"], "f_1.png is the file")
    o3 = tmp / "o3"; (o3 / "real").mkdir(parents=True); (o3 / "real" / "f_0.png").write_bytes(b"frame")
    (o3 / "f_0.png").symlink_to(o3 / "real" / "f_0.png")
    refused("reads 3: a target linked to a file read, inside the folder, is refused", o3, [o3 / "f_0.png"],
            [o3 / "real" / "f_0.png"], "it reads")
    o3x = tmp / "o3x"; o3x.mkdir(); (else_ / "f_0.png").write_bytes(b"frame"); (o3x / "f_0.png").symlink_to(else_ / "f_0.png")
    refused("reads 3: a target linked to a file read outside the folder is refused as outside", o3x, [o3x / "f_0.png"],
            [else_ / "f_0.png"], "outside the output folder")
    c4 = tmp / "c4"; c4.mkdir(); o4 = tmp / "o4"; o4.mkdir(); (o4 / "old.png").write_bytes(b"old")
    (c4 / "f_0.png").symlink_to(o4 / "old.png"); (c4 / "f_1.png").write_bytes(b"frame")
    ok, reason = may_write_under(o4, [o4 / "f_0.png", o4 / "f_1.png", o4 / "new.json"], prot, [c4 / "f_0.png", c4 / "f_1.png"])
    check("reads 4: reads that resolve into the folder but to no target are allowed", ok, reason)
    c5 = tmp / "c5"; c5.mkdir(); (c5 / "a").symlink_to(c5 / "b"); (c5 / "b").symlink_to(c5 / "a")
    o5 = tmp / "o5"
    try:
        ok, reason = may_write_under(o5, [o5 / "x.png"], prot, [c5 / "a"])
        check("reads 5: a read on a symlink loop is refused, not raised", not ok and "cannot be resolved" in reason, reason)
    except Exception as e:  # noqa: BLE001
        check("reads 5: a read on a symlink loop is refused, not raised", False, f"raised {type(e).__name__}: {e}")
    try:
        ok, reason = spares_reads([c5 / "a"], [])
        check("reads 5: a target on a symlink loop is refused, not raised", not ok and "cannot be resolved" in reason, reason)
    except Exception as e:  # noqa: BLE001
        check("reads 5: a target on a symlink loop is refused, not raised", False, f"raised {type(e).__name__}: {e}")
    a6 = tmp / "a6"; a6.mkdir(); (tmp / "p6.json").write_bytes(b"anchor"); (a6 / "start.png").symlink_to(tmp / "p6.json")
    ok, reason = may_write(tmp / "p6.json", [a6], [a6 / "start.png"])
    check("reads 6: a named file an input links to is refused", not ok and "it reads" in reason, reason)
    a6b = tmp / "a6b"; a6b.mkdir(); (a6b / "start.png").write_bytes(b"anchor")
    ok, reason = may_write(tmp / "p6b.json", [a6b], [a6b / "start.png"])
    check("reads 6: a named file no input links to is allowed", ok, reason)


def synthetic_clip(folder, n=12, size=(128, 192), head_top=24):
    """A walk in place on magenta, period 6. The figure spans rows head_top to 167 (144 rows at the default)."""
    w, h = size
    for t in range(n):
        a = canvas(w, h)
        s = 20 * math.sin(2 * math.pi * t / 6)
        a[40:120, 48:80] = (90, 90, 90)
        lx, rx = round(64 - s / 2), round(64 + s / 2)
        a[120:168, lx - 8:lx + 8] = (200, 60, 60); a[120:168, rx - 12:rx + 12] = (60, 60, 200)
        a[head_top:40, 56:72] = (220, 180, 150)
        save = folder / f"f_{t}.png"; folder.mkdir(parents=True, exist_ok=True)
        Image.fromarray(a).save(save)
    return folder


def tree_state(folder):
    """Every path under folder, with each file's sha256, so an added file or folder shows as well as a changed one."""
    return {str(p.relative_to(folder)): (hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "dir")
            for p in sorted(folder.rglob("*"))}


def refused_unchanged(name, args, folder):
    """Runs the CLI and checks it exits non-zero and leaves `folder` as it was."""
    before = tree_state(folder)
    r = cli(*args)
    check(name, r.returncode != 0 and "refusing to write" in r.stderr and tree_state(folder) == before,
          r.stderr.strip()[-160:])


def test_test_findings(tmp):
    """Refusals: an off-palette atlas, a non-positive target height, --profile with --anchor, a late refusal in run."""
    import cliptools
    f = rgba(8, 8); f[2:6, 2:6] = (200, 30, 30, 255)
    msg = raises(atlas.build, [[f]], ["walk"], tmp / "badpal", "walk", 10, np.array([[30, 30, 200]], np.uint8))
    check("atlas: frames whose colours are not in the palette are refused", msg is not None and "not in the palette" in msg, msg)
    check("atlas: an off-palette refusal writes nothing", not (tmp / "badpal" / "walk.png").exists())

    anchor = figure64(); ap = tmp / "anchors4" / "a.png"; ap.parent.mkdir(); Image.fromarray(anchor).save(ap)
    for h in (0, -5):
        msg = raises(register.build_profile, anchor, ap, h, "magenta")
        check(f"profile: target height {h} is refused", msg is not None and "above 0" in msg, msg)

    clip = synthetic_clip(tmp / "clip4"); anc = tmp / "anchors4" / "start.png"
    Image.open(clip / "f_0.png").save(anc)
    first = tmp / "run4a"
    r = cli("run", clip, first, "--anchor", anc, "--target-height", 144, "--kcentroid", 8, "--frames", 6)
    r2 = cli("run", clip, tmp / "run4b", "--profile", first / "profile.json", "--anchor", anc, "--target-height", 144,
             "--kcentroid", 8, "--frames", 6)
    check("run: --profile together with --anchor is refused", r.returncode == 0 and r2.returncode != 0
          and "not both" in r2.stderr and not (tmp / "run4b").exists(), r2.stderr.strip())

    real = cliptools.qc.absent_colours
    def refuse(*a, **k):
        raise ClipError("late refusal injected by the test")
    cliptools.qc.absent_colours = refuse
    try:
        rc = cliptools.main(["run", str(clip), str(tmp / "run4c"), "--anchor", str(anc), "--target-height", "144",
                             "--kcentroid", "8", "--frames", "6"])
    finally:
        cliptools.qc.absent_colours = real
    check("run: a refusal while measuring leaves no output folder", rc != 0 and not (tmp / "run4c").exists(), rc)


def test_cli(tmp):
    clip = synthetic_clip(tmp / "cliprun")
    anchor = tmp / "anchors" / "start.png"; anchor.parent.mkdir(exist_ok=True)
    Image.open(clip / "f_0.png").save(anchor)
    before = tree_state(clip)
    r = cli("run", clip, clip, "--anchor", anchor, "--target-height", 144, "--kcentroid", 8, "--frames", 6)
    check("safety 2: run into the input folder exits non-zero", r.returncode != 0, r.stderr.strip())
    check("safety 2: the input folder is unchanged", tree_state(clip) == before)

    out = tmp / "runout"
    r = cli("run", clip, out, "--anchor", anchor, "--target-height", 144, "--kcentroid", 8, "--frames", 6)
    check("cli: run succeeds", r.returncode == 0, r.stderr.strip()[-300:])
    if r.returncode == 0:
        rep = json.loads((out / "report.json").read_text())
        check("cli: run picks 6 frames over the 6-frame period", rep["cycle"]["period"] == 6 and len(rep["cycle"]["picks"]) == 6,
              rep["cycle"])
        check("cli: the report names each qc metric's stage", all("stage" in v for v in rep["qc"].values()))
        check("cli: atlas and profile are written", (out / "cliprun.json").is_file() and (out / "profile.json").is_file())

        tall = synthetic_clip(tmp / "cliptall", head_top=8)       # 160 rows, where the anchor's figure is 144
        out2 = tmp / "runout2"
        r = cli("run", tall, out2, "--profile", out / "profile.json", "--kcentroid", 8, "--frames", 6)
        scales = []
        if r.returncode == 0:
            rep2 = json.loads((out2 / "report.json").read_text())
            scales = [e["scale"] for e in rep["register"]] + [e["scale"] for e in rep2["register"]]
        check("register 4: a second clip run with the saved profile applies the same scale",
              len(scales) == 12 and set(scales) == {rep["profile"]["scale"]}, scales or r.stderr.strip()[-200:])

        out8 = tmp / "runout8"
        r = cli("run", clip, out8, "--anchor", anchor, "--target-height", 144, "--kcentroid", 8, "--frames", 8)
        ok = r.returncode == 0
        if ok:
            picks = json.loads((out8 / "report.json").read_text())["cycle"]["picks"]
            _, saved = load_clip(out8 / "frames")
            sheet = np.asarray(Image.open(out8 / "cliprun.png"))
            cw = sheet.shape[1] // len(picks)
            ok = len(saved) == len(picks) and all((saved[k] == sheet[:, k * cw:(k + 1) * cw]).all()
                                                  for k in range(len(picks)))
        check("cli: run's frames/ holds every pick in pick order, repeats included (8 picks, period 6)", ok,
              r.stderr.strip()[-200:])
        r = cli("palette", out8 / "palette_all.json", out8 / "frames", out / "frames")
        check("cli: palette writes a named file beside the finished frames it reads", r.returncode == 0
              and (out8 / "palette_all.json").is_file(), r.stderr.strip()[-200:])

        anchors = anchor.parent
        refused_unchanged("guard: run into the anchor's folder is refused",
                          ("run", clip, anchors / "o", "--anchor", anchor, "--target-height", 144, "--kcentroid", 8),
                          anchors)
        refused_unchanged("guard: run with a profile into its anchor's folder is refused",
                          ("run", clip, anchors / "o", "--profile", out / "profile.json", "--kcentroid", 8), anchors)
        refused_unchanged("guard: matte into the clip folder is refused", ("matte", clip, clip), clip)
        matted = tmp / "matted"
        r = cli("matte", clip, matted)
        check("cli: matte writes a matted copy", r.returncode == 0 and len(list(matted.glob("*.png"))) == 12,
              r.stderr.strip()[-200:])
        refused_unchanged("guard: profile into the anchor's folder is refused",
                          ("profile", anchor, anchors / "p.json", "--target-height", 144), anchors)
        refused_unchanged("guard: register into its input is refused",
                          ("register", matted, matted, "--profile", out / "profile.json"), matted)
        refused_unchanged("guard: register into the anchor's folder is refused",
                          ("register", matted, anchors / "reg", "--profile", out / "profile.json"), anchors)
        refused_unchanged("guard: finish into its input is refused", ("finish", matted, matted, "--kcentroid", 8), matted)
        refused_unchanged("guard: palette into a clip it reads is refused", ("palette", matted / "p.json", matted), matted)
        refused_unchanged("guard: atlas into a clip it reads is refused", ("atlas", matted, "sheet", matted), matted)

        Image.fromarray(canvas(128, 192, (10, 200, 10))).save(anchor)
        out3 = tmp / "runout3"
        r = cli("run", clip, out3, "--profile", out / "profile.json", "--kcentroid", 8, "--frames", 6)
        check("register 6: a changed anchor is refused, naming its path", r.returncode != 0 and str(anchor.resolve()) in r.stderr,
              r.stderr.strip())
        check("register 6: nothing is written", not out3.exists())

    for sub in ("matte", "cycle", "profile", "register", "finish", "palette", "atlas", "qc", "run"):
        r = cli(sub, "-h")
        check(f"cli: `{sub} -h` works", r.returncode == 0)


def test_write_paths_cli(tmp):
    """The CLI refuses a write a link under its output folder would lead out, leaving the input and output unchanged."""
    import os
    import shutil
    import cliptools
    tmp = tmp / "pathscli"; tmp.mkdir()
    clip = synthetic_clip(tmp / "clip")
    anchor = tmp / "anchors" / "start.png"; anchor.parent.mkdir(); Image.open(clip / "f_0.png").save(anchor)
    run_args = ("--anchor", anchor, "--target-height", 144, "--kcentroid", 8, "--frames", 6, "--erode", 0)

    clip11 = synthetic_clip(tmp / "clip11")
    out = tmp / "out11"; out.mkdir(); (out / "frames").symlink_to(clip11)
    before_out = tree_state(out)
    refused_unchanged("paths 11: run with OUT/frames linked to the clip is refused", ("run", clip11, out, *run_args), clip11)
    check("paths 11: run's output folder is unchanged", tree_state(out) == before_out)

    clip12 = synthetic_clip(tmp / "clip12")
    out = tmp / "out12"; out.mkdir(); (out / "f_0.png").symlink_to(clip12 / "f_0.png")
    refused_unchanged("paths 12: matte through a file link into the clip is refused", ("matte", clip12, out), clip12)

    fin = tmp / "fin"
    r1 = cli("matte", clip, tmp / "m"); r2 = cli("finish", tmp / "m", fin, "--kcentroid", 8, "--erode", 0)
    check("paths: matte and finish make an input for atlas and palette", r1.returncode == 0 and r2.returncode == 0,
          (r1.stderr + r2.stderr).strip()[-200:])
    if r1.returncode or r2.returncode:
        return
    side = tmp / "side13"; side.mkdir(); (side / "keep.txt").write_text("keep")
    refused_unchanged("paths 13: atlas with a name that leaves its folder is refused",
                      ("atlas", tmp / "a13", "../side13/x", fin), side)
    fin14 = tmp / "fin14"; shutil.copytree(fin, fin14); os.link(fin14 / "f_0.png", tmp / "p14.json")
    refused_unchanged("paths 14: palette onto a hard link to a frame it reads is refused",
                      ("palette", tmp / "p14.json", fin14), fin14)

    f = rgba(8, 8); f[2:6, 2:6] = (200, 30, 30, 255)
    msg = raises(atlas.build, [[f]], ["walk"], tmp / "new12b", "walk", 10, np.array([[30, 30, 200]], np.uint8))
    check("paths 12b: a refused atlas creates no folder", msg is not None and not (tmp / "new12b").exists(), msg)

    out = tmp / "out15"
    r1 = cli("run", clip, out, *run_args); r2 = cli("run", clip, out, *run_args)
    check("paths 15: run twice into the same output folder succeeds", r1.returncode == 0 and r2.returncode == 0,
          (r1.stderr + r2.stderr).strip()[-200:])
    m = tmp / "m15"; shutil.copytree(tmp / "m", m)
    out = tmp / "out15r"; out.mkdir(); (out / "f_0.png").symlink_to(m / "f_0.png")
    refused_unchanged("paths: register through a file link into its input is refused",
                      ("register", m, out, "--profile", tmp / "out15" / "profile.json"), m)
    m = tmp / "m15f"; shutil.copytree(tmp / "m", m)
    out = tmp / "out15f"; out.mkdir(); (out / "f_0.png").symlink_to(m / "f_0.png")
    refused_unchanged("paths: finish through a file link into its input is refused",
                      ("finish", m, out, "--kcentroid", 8, "--erode", 0), m)

    real = cliptools.may_write_under
    def written_were_checked(name, argv, out):
        seen = []
        def record(o, targets, protected, reads=(), makes=()):
            targets = list(targets); seen.extend(Path(t) for t in targets)
            return real(o, targets, protected, reads, makes)
        cliptools.may_write_under = record
        try:
            rc = cliptools.main([str(v) for v in argv])
        finally:
            cliptools.may_write_under = real
        written = {p for p in out.rglob("*")}
        missing = sorted(str(p.relative_to(out)) for p in written - set(seen))
        check(name, rc == 0 and seen and written and not missing, (rc, len(seen), missing))
    written_were_checked("paths 16: every path run writes was checked", ("run", clip, tmp / "o16", *run_args), tmp / "o16")
    written_were_checked("paths 16: every path matte writes was checked", ("matte", clip, tmp / "o16m"), tmp / "o16m")
    written_were_checked("paths 16: every path atlas writes was checked", ("atlas", tmp / "o16a", "sheet", fin), tmp / "o16a")
    written_were_checked("paths 16: every path atlas writes with a palette was checked",
                         ("atlas", tmp / "o16p", "sheet", tmp / "o16" / "frames", "--palette", tmp / "o16" / "palette.json"),
                         tmp / "o16p")


def test_read_paths_cli(tmp):
    """Each subcommand refuses to write a path that a file it reads links to, and the linked file is unchanged."""
    import builtins
    import os
    import shutil
    import cliptools
    tmp = tmp / "readscli"; tmp.mkdir()
    base = synthetic_clip(tmp / "base")
    anc = tmp / "anchors"; anc.mkdir(); Image.open(base / "f_0.png").save(anc / "start.png")
    down = ("--kcentroid", 8, "--erode", 0)
    run_args = ("--target-height", 144, *down, "--frames", 6)

    def refused_kept(name, args, linked, read_name):
        before = tree_state(linked.parent)
        r = cli(*args)
        check(name, r.returncode != 0 and "refusing to write" in r.stderr and read_name in r.stderr
              and tree_state(linked.parent) == before, r.stderr.strip()[-200:])

    def own(name):
        """A clip of its own, so a write let through under a break reaches only this check's files."""
        return synthetic_clip(tmp / name)

    c = own("c8"); o = tmp / "o8"; o.mkdir(); (c / "f_0.png").rename(o / "f_0.png"); (c / "f_0.png").symlink_to(o / "f_0.png")
    refused_kept("reads 8: matte with a frame linked to the frame it writes is refused", ("matte", c, o), o / "f_0.png",
                 "f_0.png it reads")

    ref = tmp / "ref"
    r = cli("run", base, ref, "--anchor", anc / "start.png", *run_args)
    check("reads: a reference run succeeds", r.returncode == 0, r.stderr.strip()[-200:])
    if r.returncode != 0:
        return
    m = tmp / "m"; cli("matte", base, m)

    o = tmp / "o9r"; o.mkdir(); shutil.copy(ref / "profile.json", o / "f_0.png"); pl = tmp / "p9r"; pl.mkdir()
    (pl / "profile.json").symlink_to(o / "f_0.png"); mr = tmp / "m9r"; shutil.copytree(m, mr)
    refused_kept("reads 9: register with --profile linked to a frame it writes is refused",
                 ("register", mr, o, "--profile", pl / "profile.json"), o / "f_0.png", "profile.json")
    o = tmp / "o9f"; o.mkdir(); shutil.copy(ref / "palette.json", o / "f_0.png"); pl = tmp / "p9f"; pl.mkdir()
    (pl / "pal.json").symlink_to(o / "f_0.png"); mf = tmp / "m9f"; shutil.copytree(m, mf)
    refused_kept("reads 9: finish with --palette linked to a frame it writes is refused",
                 ("finish", mf, o, *down, "--palette", pl / "pal.json"), o / "f_0.png", "pal.json")
    pdir = tmp / "p9p"; pdir.mkdir(); shutil.copy(anc / "start.png", pdir / "profile.json")
    a = tmp / "a9p"; a.mkdir(); (a / "start.png").symlink_to(pdir / "profile.json")
    refused_kept("reads 9: profile with the anchor linked to the profile file is refused",
                 ("profile", a / "start.png", pdir / "profile.json", "--target-height", 144), pdir / "profile.json", "start.png")
    fin = tmp / "fin"; cli("finish", m, fin, *down)
    f9 = tmp / "f9pal"; shutil.copytree(fin, f9); pdir = tmp / "p9pal"; pdir.mkdir()
    (f9 / "f_0.png").rename(pdir / "pal.json"); (f9 / "f_0.png").symlink_to(pdir / "pal.json")
    refused_kept("reads 9: palette with a frame linked to the palette file is refused", ("palette", pdir / "pal.json", f9),
                 pdir / "pal.json", "f_0.png")
    f9 = tmp / "f9a"; shutil.copytree(fin, f9); o = tmp / "o9a"; o.mkdir()
    (f9 / "f_0.png").rename(o / "sheet.json"); (f9 / "f_0.png").symlink_to(o / "sheet.json")
    refused_kept("reads 9: atlas with a frame linked to the descriptor it writes is refused", ("atlas", o, "sheet", f9),
                 o / "sheet.json", "f_0.png")
    o = tmp / "o9ap"; o.mkdir(); shutil.copy(ref / "palette.json", o / "sheet.png"); pl = tmp / "p9ap"; pl.mkdir()
    (pl / "pal.json").symlink_to(o / "sheet.png")
    refused_kept("reads 9: atlas with --palette linked to the sheet it writes is refused",
                 ("atlas", o, "sheet", ref / "frames", "--palette", pl / "pal.json"), o / "sheet.png", "pal.json")
    c = own("c9ra"); o = tmp / "o9ra"; o.mkdir(); a = tmp / "a9ra"; a.mkdir()
    Image.open(c / "f_0.png").save(o / "c9ra.png"); (a / "start.png").symlink_to(o / "c9ra.png")
    refused_kept("reads 9: run with the anchor linked to the atlas it writes is refused",
                 ("run", c, o, "--anchor", a / "start.png", *run_args), o / "c9ra.png", "start.png")
    c = own("c9rp"); o = tmp / "o9rp"; o.mkdir(); pl = tmp / "p9rp"; pl.mkdir()
    shutil.copy(ref / "profile.json", o / "report.json"); (pl / "profile.json").symlink_to(o / "report.json")
    refused_kept("reads 9: run with --profile linked to the report it writes is refused",
                 ("run", c, o, "--profile", pl / "profile.json", *down, "--frames", 6), o / "report.json", "profile.json")
    c = own("c9rl"); o = tmp / "o9rl"; o.mkdir(); pl = tmp / "p9rl"; pl.mkdir()
    shutil.copy(ref / "palette.json", o / "report.json"); (pl / "pal.json").symlink_to(o / "report.json")
    refused_kept("reads 9: run with --palette linked to the report it writes is refused",
                 ("run", c, o, "--anchor", anc / "start.png", *run_args, "--palette", pl / "pal.json"), o / "report.json",
                 "pal.json")

    c = own("c10"); o = tmp / "o10"; o2 = tmp / "o10b"
    rs = [cli("run", c, o, "--anchor", anc / "start.png", *run_args), cli("run", c, o, "--anchor", anc / "start.png", *run_args)]
    prof_pal = ("--profile", o / "profile.json", "--palette", o / "palette.json", *down, "--frames", 6)
    rs += [cli("run", c, o2, *prof_pal), cli("run", c, o, *prof_pal)]
    check("reads 10: re-runs, and runs reading an earlier run's profile and palette, succeed",
          all(r.returncode == 0 for r in rs), [r.returncode for r in rs] + [r.stderr.strip()[-160:] for r in rs if r.returncode])

    real_w, real_u, real_f = cliptools.may_write, cliptools.may_write_under, cliptools.may_write_file
    real_open, real_img, real_rt, real_rb = builtins.open, Image.open, Path.read_text, Path.read_bytes

    def reads_were_checked(name, argv):
        checked, opened = set(), set()
        def rec_w(o, protected, reads=()):
            reads = list(reads); checked.update(Path(p).resolve() for p in reads)
            return real_w(o, protected, reads)
        def rec_u(o, targets, protected, reads=(), makes=()):
            reads = list(reads); checked.update(Path(p).resolve() for p in reads)
            return real_u(o, targets, protected, reads, makes)
        def rec_f(o, protected, reads=()):
            reads = list(reads); checked.update(Path(p).resolve() for p in reads)
            return real_f(o, protected, reads)
        def rec_open(file, mode="r", *a, **k):
            if isinstance(file, (str, os.PathLike)) and not set(mode) & set("wax+"):
                opened.add(Path(file).resolve())
            return real_open(file, mode, *a, **k)
        def rec_img(fp, *a, **k):
            if isinstance(fp, (str, os.PathLike)):
                opened.add(Path(fp).resolve())
            return real_img(fp, *a, **k)
        def rec_rt(self, *a, **k):
            opened.add(self.resolve()); return real_rt(self, *a, **k)
        def rec_rb(self):
            opened.add(self.resolve()); return real_rb(self)
        cliptools.may_write, cliptools.may_write_under, cliptools.may_write_file = rec_w, rec_u, rec_f
        builtins.open, Image.open, Path.read_text, Path.read_bytes = rec_open, rec_img, rec_rt, rec_rb
        try:
            rc = cliptools.main([str(v) for v in argv])
        finally:
            cliptools.may_write, cliptools.may_write_under, cliptools.may_write_file = real_w, real_u, real_f
            builtins.open, Image.open, Path.read_text, Path.read_bytes = real_open, real_img, real_rt, real_rb
        missing = sorted(str(p) for p in opened - checked)
        check(name, rc == 0 and opened and not missing, (rc, len(opened), missing[:4]))

    reads_were_checked("reads 11: every file run opens is checked",
                       ("run", base, tmp / "o11", "--profile", ref / "profile.json", "--palette", ref / "palette.json",
                        *down, "--frames", 6))
    reads_were_checked("reads 11: every file run with --anchor opens is checked",
                       ("run", base, tmp / "o11a", "--anchor", anc / "start.png", *run_args))
    reads_were_checked("reads 11: every file matte opens is checked", ("matte", base, tmp / "o11m"))
    reads_were_checked("reads 11: every file finish opens is checked",
                       ("finish", m, tmp / "o11f", *down, "--palette", ref / "palette.json"))
    reads_were_checked("reads 11: every file register opens is checked",
                       ("register", m, tmp / "o11r", "--profile", ref / "profile.json"))
    reads_were_checked("reads 11: every file atlas opens is checked",
                       ("atlas", tmp / "o11t", "sheet", ref / "frames", "--palette", ref / "palette.json"))
    reads_were_checked("reads 11: every file palette opens is checked", ("palette", tmp / "o11p.json", fin))
    reads_were_checked("reads 11: every file profile opens is checked",
                       ("profile", anc / "start.png", tmp / "o11.json", "--target-height", 144))


def test_name_paths(tmp):
    """Two targets that are one file, and a target whose folder will not exist, are refused."""
    tmp = tmp / "names"; tmp.mkdir()
    clip = tmp / "clip"; clip.mkdir(); prot = [clip]

    def refused(name, out, targets, needle, makes=()):
        ok, reason = may_write_under(out, targets, prot, makes=makes)
        check(name, not ok and needle in reason, reason)

    def allowed(name, out, targets, makes=()):
        ok, reason = may_write_under(out, targets, prot, makes=makes)
        check(name, ok, reason)

    o = tmp / "o1"
    refused("names 1: a target listed twice is refused", o, [o / "palette.json", o / "palette.json"], "palette.json would be written twice")
    o = tmp / "o2"; o.mkdir(); (o / "b.json").write_text("{}"); (o / "a.json").symlink_to(o / "b.json")
    refused("names 2: two targets linked to one file are refused", o, [o / "a.json", o / "b.json"], "written twice (also as")
    o = tmp / "o3"; o.mkdir()
    refused("names 3: a target in a missing folder is refused", o, [o / "sub" / "x.png"], "sub, which is not a folder")
    o = tmp / "o4"; o.mkdir()
    allowed("names 4: a target in a folder the command makes is allowed", o, [o / "frames", o / "frames" / "a.png"],
            [o / "frames"])
    o = tmp / "o5"; (o / "sub").mkdir(parents=True)
    allowed("names 5: a target in an existing subfolder is allowed", o, [o / "sub" / "x.png"])
    o = tmp / "o6"
    allowed("names 6: a target in an output folder not yet made is allowed", o, [o / "x.png"])
    o = tmp / "o7"; o.mkdir(); (o / "f.png").write_bytes(b"file")
    ok, reason = folders_exist(o, [o / "f.png" / "x.png"])
    check("names 7: a target under a file is refused", not ok and "f.png, which is not a folder" in reason, reason)
    (o / "x.png").symlink_to(o / "f.png" / "y.png")
    ok, reason = folders_exist(o, [o / "x.png"])
    check("names 7e: a target linked under a file is refused", not ok and "f.png, which is not a folder" in reason, reason)
    o = tmp / "o7b"; o.mkdir(); (o / "x.png").symlink_to(o / "missing" / "y.png")
    refused("names 7b: a target linked into a missing folder is refused", o, [o / "x.png"], "missing, which is not a folder")
    o = tmp / "o7c"; o.mkdir(); (o / "frames").symlink_to(o / "real")
    refused("names 7c: a made folder that is a dangling link is refused", o, [o / "frames" / "a.png"], "is not a folder",
            [o / "frames"])
    o = tmp / "o7d"; o.mkdir()
    refused("names 7d: a target whose name passes through a missing folder is refused", o, [o / "sub" / ".." / "x.png"],
            "sub/.., which is not a folder")
    o = tmp / "o8"
    refused("names 8: a target under another file target is refused", o, [o / "report.json", o / "report.json" / "x.png"],
            "report.json, which is not a folder")
    o = tmp / "o9"
    allowed("names 9: run's own target list is allowed",
            o, [o / "palette.json", o / "profile.json", o / "frames", o / "frames" / "00_f_0.png", o / "frames" / "01_f_3.png",
                *atlas.outputs(o, "walk", True), o / "report.json"], [o / "frames"])
    ok, reason = distinct([tmp / "d" / "a", tmp / "d" / "b"])
    check("names: distinct targets are allowed", ok, reason)


def test_name_paths_cli(tmp):
    """run and atlas refuse an atlas name that is another of their outputs or needs a missing folder, writing nothing."""
    import shutil
    tmp = tmp / "namescli"; tmp.mkdir()
    clip = synthetic_clip(tmp / "clip")
    anc = tmp / "anchors"; anc.mkdir(); Image.open(clip / "f_0.png").save(anc / "start.png")
    down = ("--kcentroid", 8, "--erode", 0, "--frames", 6)
    run_args = ("--anchor", anc / "start.png", "--target-height", 144, *down)

    def refused_nothing(name, args, out):
        """Refused with a message, and `out` as it was: absent, or unchanged."""
        before = tree_state(out) if out.exists() else None
        r = cli(*args)
        after = tree_state(out) if out.exists() else None
        check(name, r.returncode != 0 and "refusing to write" in r.stderr and "Traceback" not in r.stderr
              and after == before, r.stderr.strip()[-200:])

    for n in ("palette", "profile", "report"):
        refused_nothing(f"names 10: run --name {n} is refused", ("run", clip, tmp / f"o10{n}", *run_args, "--name", n),
                        tmp / f"o10{n}")
    c11 = tmp / "profile"; shutil.copytree(clip, c11)
    refused_nothing("names 11: run on a clip folder named profile is refused", ("run", c11, tmp / "o11", *run_args),
                    tmp / "o11")
    ref = tmp / "ref"
    r = cli("run", clip, ref, *run_args)
    check("names: a reference run succeeds", r.returncode == 0, r.stderr.strip()[-200:])
    if r.returncode != 0:
        return
    first = sorted(p.stem for p in (ref / "frames").iterdir())[0]
    refused_nothing("names 12: run --name frames/<a picked frame> is refused",
                    ("run", clip, tmp / "o12", *run_args, "--name", f"frames/{first}"), tmp / "o12")
    refused_nothing("names 13: run --name sub/x is refused", ("run", clip, tmp / "o13", *run_args, "--name", "sub/x"),
                    tmp / "o13")
    refused_nothing("names 13c: run --name sub/../x is refused", ("run", clip, tmp / "o13c", *run_args, "--name", "sub/../x"),
                    tmp / "o13c")
    o = tmp / "o13b"; o.mkdir(); (o / "report.json").symlink_to(o / "gone" / "r.json")
    refused_nothing("names 13b: run with report.json linked into a missing folder is refused", ("run", clip, o, *run_args), o)
    frames = tmp / "frames14"; shutil.copytree(ref / "frames", frames)
    refused_nothing("names 14: atlas with a name in a missing folder is refused", ("atlas", tmp / "o14", "sub/x", frames),
                    tmp / "o14")
    o = tmp / "o15"; (o / "sub").mkdir(parents=True)
    r = cli("atlas", o, "sub/x", frames)
    check("names 15: atlas with a name in an existing folder succeeds", r.returncode == 0 and (o / "sub" / "x.png").is_file(),
          r.stderr.strip()[-200:])
    r = cli("run", clip, tmp / "o15w", *run_args, "--name", "walk")
    check("names 15: run --name walk succeeds", r.returncode == 0 and (tmp / "o15w" / "walk.json").is_file(),
          r.stderr.strip()[-200:])
    o = tmp / "o15p"
    r = cli("run", clip, o, "--profile", ref / "profile.json", "--palette", ref / "palette.json", *down, "--name", "palette")
    check("names 15: run --name palette with --palette and --profile given succeeds",
          r.returncode == 0 and "frames" in json.loads((o / "palette.json").read_text()), r.stderr.strip()[-200:])


def test_folder_paths(tmp):
    """An output folder that mkdir cannot make, and a named file whose folder does not exist, are refused."""
    tmp = tmp / "folders"; tmp.mkdir()
    clip = tmp / "clip"; clip.mkdir(); prot = [clip]
    L = tmp / "L"; L.symlink_to(tmp / "missing")
    ok, reason = may_write_under(L, [L / "x.png"], prot)
    check("folders 1: an output folder that is a dangling link is refused", not ok and f"{L} is not a folder" in reason, reason)
    ok, reason = may_write_under(L / "sub", [L / "sub" / "x.png"], prot)
    check("folders 2: an output folder below a dangling link is refused", not ok and f"{L} is not a folder" in reason, reason)
    real = tmp / "real"; real.mkdir(); LD = tmp / "LD"; LD.symlink_to(real)
    ok, reason = may_write_under(LD, [LD / "x.png"], prot)
    check("folders 3: an output folder linked to an existing folder is allowed", ok, reason)
    ok, reason = may_write_under(tmp / "n1" / "n2", [tmp / "n1" / "n2" / "x.png"], prot)
    check("folders 4: an output folder whose parents are missing too is allowed", ok, reason)
    F = tmp / "F"; F.write_bytes(b"file")
    ok, reason = folders_exist(F / "sub", [F / "sub" / "x.png"])
    check("folders 5: an output folder below a file is refused", not ok and f"{F} is not a folder" in reason, reason)
    ok, reason = may_write_under(L / ".." / "x", [L / ".." / "x" / "a.png"], prot)
    check("folders 6: an output folder named with .. through a dangling link is refused",
          not ok and f"{L} is not a folder" in reason, reason)
    ok, reason = may_write_under(F, [F / "x.png"], prot)
    check("folders 7: an output folder that is a file is refused per target first", not ok and "cannot be read" in reason,
          reason)

    D = tmp / "D"; D.mkdir()
    ok, reason = may_write_file(tmp / "NOPE" / "p.json", prot)
    check("file 1: a named file in a missing folder is refused", not ok and "NOPE, which is not a folder" in reason, reason)
    ok, reason = may_write_file(D / "p.json", prot)
    check("file 2: a named file in an existing folder is allowed", ok, reason)
    (D / "l.json").symlink_to(tmp / "gone" / "p.json")
    ok, reason = may_write_file(D / "l.json", prot)
    check("file 3: a named file linked into a missing folder is refused", not ok and "gone, which is not a folder" in reason,
          reason)
    ok, reason = may_write_file(D / "sub" / ".." / "p.json", prot)
    check("file 4: a named file whose name passes through a missing folder is refused",
          not ok and "sub/.., which is not a folder" in reason, reason)
    ok, reason = may_write_file(L / "p.json", prot)
    check("file 5: a named file below a dangling link is refused", not ok and "which is not a folder" in reason, reason)
    ok, reason = may_write_file(clip / "p.json", prot)
    check("file 6: a named file inside a protected folder is refused", not ok and "inside the protected folder" in reason,
          reason)
    ok, reason = may_write_file("p.json", prot)
    check("file 7: a bare file name in the working folder is allowed", ok, reason)
    D2 = tmp / "D2"; D2.mkdir(); (D / "q.json").symlink_to(D2 / "q.json")
    ok, reason = may_write_file(D / "q.json", prot)
    check("file 8: a named file that is a dangling link into an existing folder is allowed", ok, reason)
    ok, reason = may_write_file(F / "p.json", prot)
    check("file 9: a named file under a file is refused by may_write first", not ok and "cannot be read" in reason, reason)


def test_folder_paths_cli(tmp):
    """Each subcommand refuses a named file in a missing folder or an output folder mkdir cannot make, writing nothing."""
    tmp = tmp / "folderscli"; tmp.mkdir()
    clip = synthetic_clip(tmp / "clip")
    anc = tmp / "anchors"; anc.mkdir(); Image.open(clip / "f_0.png").save(anc / "start.png")
    down = ("--kcentroid", 8, "--erode", 0)
    run_args = ("--anchor", anc / "start.png", "--target-height", 144, *down, "--frames", 6)
    missing = tmp / "missing"
    L = tmp / "L"; L.symlink_to(missing)

    def refused_nothing(name, args, absent):
        """Refused with a message, no traceback, `absent` still absent and `L` still a dangling link."""
        r = cli(*args)
        check(name, r.returncode != 0 and "refusing to write" in r.stderr and "Traceback" not in r.stderr
              and not absent.exists() and L.is_symlink() and not missing.exists(), r.stderr.strip()[-200:])

    ref = tmp / "ref"
    r = cli("run", clip, ref, *run_args)
    check("folders: a reference run succeeds", r.returncode == 0, r.stderr.strip()[-200:])
    if r.returncode != 0:
        return
    m = tmp / "m"; cli("matte", clip, m)

    refused_nothing("folders cli 1: profile into a missing folder is refused",
                    ("profile", anc / "start.png", tmp / "NOPE1" / "p.json", "--target-height", 144), tmp / "NOPE1")
    refused_nothing("folders cli 2: palette into a missing folder is refused",
                    ("palette", tmp / "NOPE2" / "p.json", ref / "frames"), tmp / "NOPE2")
    for sub, args in (("matte", ("matte", clip, L)),
                      ("register", ("register", m, L, "--profile", ref / "profile.json")),
                      ("finish", ("finish", clip, L, *down)),
                      ("atlas", ("atlas", L, "x", ref / "frames")),
                      ("run", ("run", clip, L, *run_args))):
        refused_nothing(f"folders cli 3: {sub} into a dangling link is refused", args, missing)
    refused_nothing("folders cli 4: matte below a dangling link is refused", ("matte", clip, L / "sub"), missing)
    D = tmp / "D5"; D.mkdir(); (D / "p.json").symlink_to(tmp / "gone" / "p.json")
    refused_nothing("folders cli 5: profile through a link into a missing folder is refused",
                    ("profile", anc / "start.png", D / "p.json", "--target-height", 144), tmp / "gone")

    D = tmp / "D6"; D.mkdir()
    r = cli("profile", anc / "start.png", D / "p.json", "--target-height", 144)
    check("folders cli 6: profile into an existing folder succeeds", r.returncode == 0 and (D / "p.json").is_file(),
          r.stderr.strip()[-200:])
    r = cli("palette", D / "pal.json", ref / "frames")
    check("folders cli 6: palette into an existing folder succeeds", r.returncode == 0 and (D / "pal.json").is_file(),
          r.stderr.strip()[-200:])
    r = cli("matte", clip, tmp / "n1" / "n2")
    check("folders cli 6: matte into missing nested folders succeeds",
          r.returncode == 0 and len(list((tmp / "n1" / "n2").glob("*.png"))) == 12, r.stderr.strip()[-200:])
    real = tmp / "real"; real.mkdir(); LD = tmp / "LD"; LD.symlink_to(real)
    r = cli("matte", clip, LD)
    check("folders cli 6: matte into a link to an existing folder succeeds",
          r.returncode == 0 and len(list(real.glob("*.png"))) == 12, r.stderr.strip()[-200:])


def _locked(path, mode):
    """Sets `path`'s mode and returns whether the user is now denied writing it: a run as root is not, so a check
    built on it would pass for nothing."""
    path.chmod(mode)
    return not os.access(path, os.W_OK | os.X_OK) if path.is_dir() else not os.access(path, os.W_OK)


def _chain(folder, n, end):
    """n absolute links in `folder`, l0 -> l1 -> ... -> `end`; returns l0."""
    for i in range(n):
        (folder / f"l{i}").symlink_to(folder / f"l{i + 1}" if i + 1 < n else end)
    return folder / "l0"


def test_residual_paths(tmp):
    """A named output that is a folder, a named link whose target passes through a missing folder, and a write the
    user may not make are refused; their accepted neighbours are not."""
    tmp = tmp / "residual"; tmp.mkdir()
    clip = tmp / "clip"; clip.mkdir(); prot = [clip]
    S = tmp / "S"; S.mkdir(); D = tmp / "D"; D.mkdir()
    ok, reason = may_write_file(S, prot)
    check("dir 1: a named output that is a folder is refused", not ok and f"{S} is a folder" in reason, reason)
    LS = tmp / "LS"; LS.symlink_to(S)
    ok, reason = may_write_file(LS, prot)
    check("dir 2: a named output linked to a folder is refused", not ok and "is a folder" in reason, reason)
    ok, reason = may_write_file(D / "new.json", prot)
    check("dir 3: a new named file in a folder is allowed", ok, reason)
    ok, reason = may_write_file(D / "gone" / "..", prot)
    check("dir 4: a named folder through a missing folder keeps the missing folder's refusal",
          not ok and f"needs the folder {D / 'gone'}," in reason, reason)
    ok, reason = may_write_file(clip, prot)
    check("dir 5: a named folder that is protected keeps the protected refusal",
          not ok and "is the protected folder" in reason, reason)

    (D / "q.json").symlink_to("gone/../r.json")
    ok, reason = may_write_file(D / "q.json", prot)
    check("link 1: a named link through a missing folder and .. is refused",
          not ok and f"{D / 'q.json'} links to" in reason and f"folder {D / 'gone'}/.. is not" in reason, reason)
    (D / "sub2").mkdir(); (D / "q2.json").symlink_to("sub2/../r2.json")
    ok, reason = may_write_file(D / "q2.json", prot)
    check("link 2: a named link through an existing folder and .. is allowed", ok, reason)
    E = tmp / "E"; E.mkdir(); (D / "c.json").symlink_to(E / "s.json"); (E / "s.json").symlink_to("gone/../r.json")
    ok, reason = may_write_file(D / "c.json", prot)
    check("link 3: the second link of a chain through a missing folder is refused",
          not ok and f"folder {E / 'gone'}/.. is not" in reason, reason)
    D2 = tmp / "D2"; D2.mkdir(); (D / "ok.json").symlink_to(D2 / "new.json")
    ok, reason = may_write_file(D / "ok.json", prot)
    check("link 4: a dangling named link into an existing folder is allowed", ok, reason)
    c40 = tmp / "c40"; c40.mkdir(); c41 = tmp / "c41"; c41.mkdir()
    ok, reason = may_write_file(_chain(c40, 40, c40 / "final.json"), prot)
    check("link 5: a chain of 40 links is allowed", ok, reason)
    ok, reason = may_write_file(_chain(c41, 41, c41 / "final.json"), prot)
    check("link 6: a chain of 41 links is refused", not ok and "more than 40 links" in reason, reason)
    here = os.getcwd()
    try:
        os.chdir(D); Path("ok3.json").symlink_to("new3.json")
        ok, reason = may_write_file("ok3.json", prot)
    finally:
        os.chdir(here)
    check("link 7: a bare-name link to a bare name in the working folder is allowed", ok, reason)

    RO = tmp / "RO"; RO.mkdir(); W = tmp / "W"; W.mkdir(); (W / "ro.json").write_text("x")
    RO2 = tmp / "RO2"; RO2.mkdir(); (RO2 / "p.json").write_text("x")
    RP = tmp / "RP"; RP.mkdir(); ROP = tmp / "ROP"; (ROP / "sub").mkdir(parents=True); X = tmp / "X"; X.mkdir()
    (RO / "q.json").symlink_to("gone/../r.json")
    locked = [RO, RO2, RP, ROP, X]
    try:
        fixtures = (_locked(RO, 0o555) and _locked(W / "ro.json", 0o444) and _locked(RO2, 0o555)
                    and _locked(RP, 0o555) and _locked(ROP, 0o555) and _locked(X, 0o655))
        check("perm: the read-only fixtures deny this user", fixtures, f"euid {os.geteuid()}")
        ok, reason = can_write(RO / "p.json")
        check("perm 1: a new file in a read-only folder is refused", not ok and f"permission in {RO}" in reason, reason)
        ok, reason = can_write(W / "p.json")
        check("perm 2: a new file in a writable folder is allowed", ok, reason)
        ok, reason = can_write(W / "ro.json")
        check("perm 3: a read-only file in a writable folder is refused", not ok and "ro.json is not writable" in reason,
              reason)
        ok, reason = can_write(RO2 / "p.json")
        check("perm 4: a writable file in a read-only folder is allowed", ok, reason)
        ok, reason = can_write(RP / "new" / "x.png")
        check("perm 5: a file in a missing folder under a read-only folder is refused",
              not ok and f"permission in {RP}" in reason, reason)
        ok, reason = can_write(ROP / "sub" / "x.png")
        check("perm 6: a file in a writable folder under a read-only one is allowed", ok, reason)
        ok, reason = can_write(X / "p.json")
        check("perm 7: a new file in a folder that cannot be searched is refused",
              not ok and f"permission in {X}" in reason, reason)
        ok, reason = may_write_under(RO, [RO / "x.png"], prot)
        check("perm 8: may_write_under refuses a target the user may not write",
              not ok and f"permission in {RO}" in reason, reason)
        ok, reason = may_write_file(RO / "p.json", prot)
        check("perm 9: may_write_file refuses a file the user may not write",
              not ok and f"permission in {RO}" in reason, reason)
        ok, reason = can_write(S)
        check("perm 10: an existing folder target is allowed", ok, reason)
        ok, reason = can_write("/dev/null")
        check("perm 11: a writable device in a read-only folder is allowed", ok, reason)
        ok, reason = may_write_under(RO, [RO / "sub" / "x.png"], prot)
        check("perm 12: may_write_under refuses a missing folder before permission",
              not ok and f"needs the folder {RO / 'sub'}," in reason, reason)
        ok, reason = may_write_under(W, [W / "ro.json"], prot, reads=[W / "ro.json"])
        check("perm 13: may_write_under refuses permission before a file it reads",
              not ok and "ro.json is not writable" in reason, reason)
        ok, reason = may_write_file(RO / "NOPE" / "p.json", prot)
        check("perm 14: may_write_file refuses a missing folder before permission",
              not ok and f"needs the folder {RO / 'NOPE'}," in reason, reason)
        ok, reason = may_write_file(RO / "q.json", prot)
        check("perm 15: may_write_file refuses a link through a missing folder before permission",
              not ok and f"{RO / 'q.json'} links to" in reason, reason)
    finally:
        for p in locked:
            p.chmod(0o755)
        (W / "ro.json").chmod(0o644)


def test_residual_paths_cli(tmp):
    """Each of the three refusals reaches the CLI with a message and nothing written; the neighbours accepted before
    still write."""
    tmp = tmp / "residualcli"; tmp.mkdir()
    clip = synthetic_clip(tmp / "clip")
    anc = tmp / "anchors"; anc.mkdir(); A = anc / "start.png"; Image.open(clip / "f_0.png").save(A)
    down = ("--kcentroid", 8, "--erode", 0)
    run_args = ("--anchor", A, "--target-height", 144, *down, "--frames", 6)
    ref = tmp / "ref"
    r = cli("run", clip, ref, *run_args)
    check("residual: a reference run succeeds", r.returncode == 0, r.stderr.strip()[-200:])
    if r.returncode != 0:
        return
    fin, prof = ref / "frames", ref / "profile.json"
    m = tmp / "m"; cli("matte", clip, m)

    def refused(name, args, folder):
        """Exit 2 with a refusal and no traceback, and `folder` holding what it held before."""
        before = tree_state(folder)
        r = cli(*args)
        check(name, r.returncode == 2 and "refusing to write" in r.stderr and "Traceback" not in r.stderr
              and tree_state(folder) == before, r.stderr.strip()[-200:])

    D = tmp / "D"; D.mkdir(); (D / "q.json").symlink_to("gone/../r.json")
    refused("residual cli 1: profile through a link via a missing folder and .. is refused",
            ("profile", A, D / "q.json", "--target-height", 144), D)
    refused("residual cli 1: palette through a link via a missing folder and .. is refused",
            ("palette", D / "q.json", fin), D)
    S = tmp / "S"; S.mkdir()
    refused("residual cli 2: profile into an existing folder's name is refused", ("profile", A, S, "--target-height", 144), S)
    refused("residual cli 2: palette into an existing folder's name is refused", ("palette", S, fin), S)

    RO = tmp / "RO"; RO.mkdir(); W = tmp / "W"; W.mkdir(); (W / "ro.json").write_text("x")
    outs = {sub: (tmp / f"ro_{sub}", tmp / f"rp_{sub}") for sub in ("matte", "register", "finish", "atlas", "run")}
    M = tmp / "frames444"; cli("matte", clip, M)
    locked = [RO, *(p for pair in outs.values() for p in pair)]
    try:
        for p in locked[1:]:
            p.mkdir()
        ok = all(_locked(p, 0o555) for p in locked) and _locked(W / "ro.json", 0o444)
        ok = all([_locked(f, 0o444) for f in M.iterdir()]) and ok
        check("residual cli: the read-only fixtures deny this user", ok, f"euid {os.geteuid()}")
        refused("residual cli 3: profile into a read-only folder is refused",
                ("profile", A, RO / "p.json", "--target-height", 144), RO)
        refused("residual cli 3: palette into a read-only folder is refused", ("palette", RO / "p.json", fin), RO)
        refused("residual cli 3: profile over a read-only file is refused",
                ("profile", A, W / "ro.json", "--target-height", 144), W)
        for sub, (ro, rp) in outs.items():
            args = {"matte": ("matte", clip), "register": ("register", m), "finish": ("finish", clip),
                    "atlas": ("atlas",), "run": ("run", clip)}[sub]
            tail = {"register": ("--profile", prof), "finish": down, "atlas": ("x", fin), "run": run_args}.get(sub, ())
            refused(f"residual cli 4: {sub} into a read-only folder is refused", (*args, ro, *tail), ro)
            refused(f"residual cli 4: {sub} into a new folder under a read-only one is refused", (*args, rp / "new", *tail), rp)
        sums = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in M.iterdir()}
        refused("residual cli 5: matte over read-only frames is refused", ("matte", clip, M), M)
        check("residual cli 5: the read-only frames are unchanged",
              sums == {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in M.iterdir()})
    finally:
        for p in locked:
            p.chmod(0o755)
        (W / "ro.json").chmod(0o644)
        for f in (M.iterdir() if M.is_dir() else ()):
            f.chmod(0o644)

    D2 = tmp / "D2"; D2.mkdir(); (D / "ok.json").symlink_to(D2 / "new.json")
    r = cli("profile", A, D / "ok.json", "--target-height", 144)
    check("residual cli 6: profile through a dangling link into an existing folder writes",
          r.returncode == 0 and (D2 / "new.json").is_file(), r.stderr.strip()[-200:])
    (D / "sub2").mkdir(); (D / "ok2.json").symlink_to("sub2/../new2.json")
    r = cli("profile", A, D / "ok2.json", "--target-height", 144)
    check("residual cli 6: profile through a link via an existing folder and .. writes",
          r.returncode == 0 and (D / "new2.json").is_file(), r.stderr.strip()[-200:])
    for name, args in (("profile", ("profile", A, "/dev/null", "--target-height", 144)), ("palette", ("palette", "/dev/null", fin))):
        r = cli(*args)
        check(f"residual cli 6: {name} into /dev/null succeeds", r.returncode == 0, r.stderr.strip()[-200:])
    c40 = tmp / "c40"; c40.mkdir()
    r = cli("profile", A, _chain(c40, 40, c40 / "final.json"), "--target-height", 144)
    check("residual cli 6: profile through a chain of 40 links writes", r.returncode == 0 and (c40 / "final.json").is_file(),
          r.stderr.strip()[-200:])
    RO2 = tmp / "RO2"; RO2.mkdir(); (RO2 / "p.json").write_text("x")
    M2 = tmp / "rw_frames"; cli("matte", clip, M2)
    ROP = tmp / "ROP"; (ROP / "sub").mkdir(parents=True)
    try:
        ok = _locked(RO2, 0o555) and _locked(M2, 0o555) and _locked(ROP, 0o555)
        check("residual cli 6: the read-only fixtures deny this user", ok, f"euid {os.geteuid()}")
        r = cli("profile", A, RO2 / "p.json", "--target-height", 144)
        check("residual cli 6: profile over a writable file in a read-only folder rewrites it",
              r.returncode == 0 and (RO2 / "p.json").read_text() != "x", r.stderr.strip()[-200:])
        before = {f.name: f.stat().st_mtime_ns for f in M2.iterdir()}
        r = cli("matte", clip, M2)
        after = {f.name: f.stat().st_mtime_ns for f in M2.iterdir()}
        check("residual cli 6: matte into a read-only folder holding every frame rewrites them",
              r.returncode == 0 and before.keys() == after.keys() and all(before[k] != after[k] for k in before),
              r.stderr.strip()[-200:])
        r = cli("matte", clip, ROP / "sub")
        check("residual cli 6: matte into a writable folder under a read-only one writes",
              r.returncode == 0 and len(list((ROP / "sub").glob("*.png"))) == 12, r.stderr.strip()[-200:])
    finally:
        for p in (RO2, M2, ROP):
            p.chmod(0o755)


def _fchain(base, hops, end):
    """`hops` absolute links in base/E, each reached through the folder link base/F -> E, the last pointing at `end`;
    returns base/F/l0. Opening it follows 2 x hops links."""
    E = base / "E"; E.mkdir(parents=True); F = base / "F"; F.symlink_to("E")
    for i in range(hops):
        (E / f"l{i}").symlink_to(F / f"l{i + 1}" if i + 1 < hops else end)
    return F / "l0"


def _eloop(path):
    """Whether the kernel refuses to look `path` up for too many links (stat only reads)."""
    try:
        os.stat(path)
    except OSError as e:
        return e.errno == 40
    return False


def test_target_paths(tmp):
    """A target under an output folder that is a folder, a target linked through a missing folder, and a lookup past
    the kernel's 40 links are refused; their accepted neighbours, and run's frames/ folder, are not."""
    tmp = tmp / "targets"; tmp.mkdir()
    clip = tmp / "clip"; clip.mkdir(); prot = [clip]

    def under(name):
        O = tmp / name; O.mkdir()
        return O

    O = under("d1"); (O / "f.png").mkdir()
    ok, reason = may_write_under(O, [O / "f.png"], prot)
    check("dir 1: a target that is a folder is refused", not ok and f"{O / 'f.png'} is a folder" in reason, reason)
    O = under("d2"); (O / "f.png").write_bytes(b"x")
    check("dir 2: a target that is a file is allowed", may_write_under(O, [O / "f.png"], prot)[0])
    O = under("d3")
    check("dir 3: a missing target is allowed", may_write_under(O, [O / "f.png"], prot)[0])
    O = under("d4"); (O / "frames").mkdir()
    ok, reason = may_write_under(O, [O / "frames", O / "frames" / "a.png"], prot, makes=[O / "frames"])
    check("dir 4: a folder target the command makes is allowed", ok, reason)
    O = under("d5"); (O / "frames").mkdir()
    ok, reason = may_write_under(O, [O / "frames"], prot)
    check("dir 5: the same folder target outside makes is refused", not ok and "is a folder" in reason, reason)
    O = under("d6"); (O / "sub").mkdir(); (O / "f.png").symlink_to("sub")
    ok, reason = may_write_under(O, [O / "f.png"], prot)
    check("dir 6: a target linked to a folder in the output folder is refused", not ok and "is a folder" in reason, reason)
    O = under("d7"); (tmp / "elsewhere").mkdir(); (O / "f.png").symlink_to("../elsewhere")
    ok, reason = may_write_under(O, [O / "f.png"], prot)
    check("dir 7: a target linked to a folder outside keeps the outside refusal", not ok and "outside the output folder"
          in reason, reason)
    O = under("d8"); (O / "f.png").mkdir()
    ok, reason = may_write_under(O, [O / "f.png", O / "nope" / "y.png"], prot)
    check("dir 8: a missing folder is refused before a folder target", not ok and "needs the folder" in reason, reason)

    O = under("w1"); (O / "f.png").symlink_to("gone/../x.png")
    ok, reason = may_write_under(O, [O / "f.png"], prot)
    check("walk 1: a target linked through a missing folder and .. is refused",
          not ok and f"folder {O / 'gone'}/.. is not" in reason, reason)
    O = under("w2"); (O / "sub2").mkdir(); (O / "f.png").symlink_to("sub2/../x.png")
    check("walk 2: a target linked through an existing folder and .. is allowed", may_write_under(O, [O / "f.png"], prot)[0])
    O = under("w3"); (O / "E").mkdir(); (O / "f.png").symlink_to(O / "E" / "s.png"); (O / "E" / "s.png").symlink_to("gone/../t.png")
    ok, reason = may_write_under(O, [O / "f.png"], prot)
    check("walk 3: the second link of a target's chain through a missing folder is refused",
          not ok and f"folder {O / 'E' / 'gone'}/.. is not" in reason, reason)
    O = under("w4"); (O / "f.png").symlink_to("gone/../x.png")
    ok, reason = may_write_under(O, [O / "f.png", O / "nope" / "y.png"], prot)
    check("walk 4: a missing folder is refused before the walk", not ok and "needs the folder" in reason, reason)
    for n, link in (("w5", "frames/r.json"), ("w6", "frames/../r.json")):
        O = under(n); (O / "report.json").symlink_to(link)
        ok, reason = may_write_under(O, [O / "frames", O / "report.json"], prot, makes=[O / "frames"])
        check(f"{n.replace('w', 'walk ')}: a target linked into a folder the command makes ({link}) is allowed", ok, reason)
    O = under("w7"); (O / "report.json").symlink_to("nope/../r.json")
    ok, reason = may_write_under(O, [O / "frames", O / "report.json"], prot, makes=[O / "frames"])
    check("walk 7: a link through a missing folder that is not made is refused",
          not ok and f"folder {O / 'nope'}/.. is not" in reason, reason)
    O = under("w9"); (O / "f.txt").write_text("x"); (O / "report.json").symlink_to("f.txt/../r.json")
    ok, reason = may_write_under(O, [O / "frames", O / "report.json"], prot, makes=[O / "frames"])
    check("walk 9: a link through a part that is a file is refused", not ok and f"folder {O / 'f.txt'}/.. is not"
          in reason, reason)
    for n, link in (("w10a", "fr/r.json"), ("w10b", "fr/../r.json")):
        O = under(n); (O / "fr").symlink_to("frames"); (O / "report.json").symlink_to(link)
        ok, reason = may_write_under(O, [O / "frames", O / "report.json"], prot, makes=[O / "frames"])
        check(f"walk 10: a target linked through a link to a folder the command makes ({link}) is allowed", ok, reason)
    O = under("w11"); (O / "fr").symlink_to("gone/../frames"); (O / "report.json").symlink_to("fr/r.json")
    ok, reason = may_write_under(O, [O / "frames", O / "report.json"], prot, makes=[O / "frames"])
    check("walk 11: a link to a made folder through a missing folder is refused", not ok
          and f"folder {O / 'fr'} is not" in reason, reason)
    O = under("w12"); (O / "fa").symlink_to("fb"); (O / "fb").symlink_to("fa")
    box = []
    worker = threading.Thread(target=lambda: box.append(safety._made_on_the_way(O / "fa", {O / "frames"})), daemon=True)
    worker.start(); worker.join(5)
    check("walk 12: a folder link loop on the way is refused, within 5 s", not worker.is_alive() and box == [False], box)
    D = under("w8"); (D / "q.json").symlink_to("frames/../r.json")
    ok, reason = may_write_file(D / "q.json", prot)
    check("walk 8: a named file's walk does not pass a missing folder", not ok and f"folder {D / 'frames'}/.. is not"
          in reason, reason)

    flat = []
    for n in (1, 39, 40, 41):
        f = tmp / f"flat{n}"; f.mkdir(); (f / "end").write_text("x")
        flat.append((f"{n} links in one folder", _chain(f, n, f / "end"), n))
    for h in (20, 21):
        b = tmp / f"fc{h}"; e = b / "end"; l0 = _fchain(b, h, e); e.write_text("x")
        flat.append((f"{h} hops through a folder link", l0, 2 * h))
    for h in (19, 20):
        b = tmp / f"fd{h}"; e = b / "end"; l0 = _fchain(b, h, e); e.write_text("x"); (b / "front").symlink_to(l0)
        flat.append((f"a link to {h} hops through a folder link", b / "front", 2 * h + 1))
    for label, path, want in flat:
        got = lookup_links(path)
        check(f"count 1: {label} follows {want} links, ELOOP above 40", got == min(want, 41)
              and (got > 40) == _eloop(path), (got, _eloop(path)))
    b = tmp / "nc20"; (b / "out").mkdir(parents=True)
    ok, reason = may_write_file(_fchain(b, 20, b / "out" / "p.json"), prot)
    check("count 2: a named file 40 links away is allowed", ok, reason)
    b = tmp / "nc21"; (b / "out").mkdir(parents=True)
    ok, reason = may_write_file(_fchain(b, 21, b / "out" / "p.json"), prot)
    check("count 3: a named file 42 links away is refused", not ok and "follows more than 40 links" in reason, reason)
    for h, allowed in ((19, True), (20, False)):
        b = tmp / f"uc{h}"; O = b / "out"; O.mkdir(parents=True)
        (O / "f.png").symlink_to(_fchain(b, h, O / "real.png"))
        ok, reason = may_write_under(O, [O / "f.png"], prot)
        check(f"count {4 if allowed else 5}: a target {2 * h + 1} links away is {'allowed' if allowed else 'refused'}",
              ok if allowed else (not ok and "follows more than 40 links" in reason), reason)
    S = tmp / "S6"; S.mkdir(); R = tmp / "R6"; (R / "D").mkdir(parents=True); (R / "D" / "end").write_text("x")
    (R / "D" / "c").symlink_to("end")
    (S / "a").symlink_to("b"); (S / "b").symlink_to(os.path.join("..", "R6", "D", "c"))
    here = os.getcwd()
    try:
        os.chdir(R); got = lookup_links(os.path.relpath(S / "a", R))
    finally:
        os.chdir(here)
    check("count 6: relative links resolve from their own folder, and .. from the physical parent", got == 3, got)
    L = tmp / "loop"; L.mkdir(); (L / "x").symlink_to("y"); (L / "y").symlink_to("x")
    box = []
    worker = threading.Thread(target=lambda: box.append(lookup_links(L / "x")), daemon=True)
    worker.start(); worker.join(5)
    check("count 7: a link loop's count stops above 40, within 5 s", not worker.is_alive() and box == [41], box)
    c41 = tmp / "o41"; c41.mkdir()
    ok, reason = may_write_file(_chain(c41, 41, c41 / "final.json"), prot)
    check("count 8: 41 named links keep the walk's message", not ok and "passes through more than 40 links" in reason, reason)

    O = tmp / "po"; O.mkdir(); (O / "f.png").mkdir()
    try:
        fixture = _locked(O, 0o500)
        check("perm order: the read-only output folder denies this user", fixture, f"euid {os.geteuid()}")
        ok, reason = may_write_under(O, [O / "g.png", O / "f.png"], prot)
        check("perm order: every target's folder check runs before any permission check", not ok and "is a folder"
              in reason, reason)
    finally:
        O.chmod(0o755)


def test_target_paths_cli(tmp):
    """The CLI refuses a folder target, a target linked through a missing folder and a lookup past 40 links, leaving
    the output folder as it was; the accepted neighbours still write."""
    tmp = tmp / "targetscli"; tmp.mkdir()
    clip = synthetic_clip(tmp / "clip")
    anchor = tmp / "anchors" / "start.png"; anchor.parent.mkdir(); Image.open(clip / "f_0.png").save(anchor)
    run_args = ("--anchor", anchor, "--target-height", 144, "--kcentroid", 8, "--frames", 6)
    r = cli("run", clip, tmp / "r0", *run_args); prof = tmp / "r0" / "profile.json"
    first = sorted(p.name for p in (tmp / "r0" / "frames").iterdir())[0]
    matted = tmp / "matted"; cli("matte", clip, matted)

    def refused(name, args, O):
        before = tree_state(O)
        r = cli(*args)
        check(name, r.returncode == 2 and "refusing to write" in r.stderr and "Traceback" not in r.stderr
              and tree_state(O) == before, r.stderr.strip()[-200:])

    for sub, args in (("matte", ("matte", clip)), ("register", ("register", matted)), ("finish", ("finish", matted))):
        O = tmp / f"c1_{sub}"; (O / "f_0.png").mkdir(parents=True)
        extra = {"register": ("--profile", prof), "finish": ("--kcentroid", 8)}.get(sub, ())
        refused(f"targets cli 1: {sub} with OUT/f_0.png a folder is refused", (*args, O, *extra), O)
    O = tmp / "c1_atlas"; (O / "sheet.png").mkdir(parents=True)
    refused("targets cli 1: atlas with OUT/sheet.png a folder is refused", ("atlas", O, "sheet", matted), O)
    O = tmp / "c2_report"; (O / "report.json").mkdir(parents=True)
    refused("targets cli 2: run with OUT/report.json a folder writes nothing", ("run", clip, O, *run_args), O)
    O = tmp / "c2_frame"; (O / "frames" / first).mkdir(parents=True)
    refused("targets cli 2: run with its first frame a folder writes nothing", ("run", clip, O, *run_args), O)
    O = tmp / "c3_matte"; O.mkdir(); (O / "f_0.png").symlink_to("gone/../x.png")
    refused("targets cli 3: matte with OUT/f_0.png -> gone/../x.png is refused", ("matte", clip, O), O)
    O = tmp / "c3_run"; O.mkdir(); (O / "report.json").symlink_to("gone/../r.json")
    refused("targets cli 3: run with OUT/report.json -> gone/../r.json writes nothing", ("run", clip, O, *run_args), O)
    check("targets cli 3: the missing folders were not made", not (tmp / "c3_matte" / "gone").exists()
          and not (tmp / "c3_run" / "gone").exists())
    b = tmp / "c4p"; (b / "out").mkdir(parents=True); l0 = _fchain(b, 21, b / "out" / "p.json")
    refused("targets cli 4: profile 42 links away is refused", ("profile", anchor, l0, "--target-height", 144), b / "out")
    b = tmp / "c4m"; O = b / "out"; O.mkdir(parents=True); (O / "f_0.png").symlink_to(_fchain(b, 20, O / "real.png"))
    refused("targets cli 4: matte with a target 41 links away is refused", ("matte", clip, O), O)

    O = tmp / "c5_frames"; (O / "frames").mkdir(parents=True)
    r = cli("run", clip, O, *run_args)
    check("targets cli 5: run into an existing frames/ folder writes", r.returncode == 0 and (O / "report.json").is_file(),
          r.stderr.strip()[-200:])
    O = tmp / "c5_sub2"; (O / "sub2").mkdir(parents=True); (O / "f_0.png").symlink_to("sub2/../x.png")
    r = cli("matte", clip, O)
    check("targets cli 5: matte through sub2/.. writes x.png", r.returncode == 0 and (O / "x.png").is_file(),
          r.stderr.strip()[-200:])
    b = tmp / "c5p"; (b / "out").mkdir(parents=True); l0 = _fchain(b, 20, b / "out" / "p.json")
    r = cli("profile", anchor, l0, "--target-height", 144)
    check("targets cli 5: profile 40 links away writes", r.returncode == 0 and (b / "out" / "p.json").is_file(),
          r.stderr.strip()[-200:])
    b = tmp / "c5m"; O = b / "out"; O.mkdir(parents=True); (O / "f_0.png").symlink_to(_fchain(b, 19, O / "real.png"))
    r = cli("matte", clip, O)
    check("targets cli 5: matte with a target 39 links away writes", r.returncode == 0 and (O / "real.png").is_file(),
          r.stderr.strip()[-200:])
    for n, link in (("c5b_report", "frames/r.json"), ("c5b_atlas", "frames/x.png")):
        O = tmp / n; O.mkdir()
        name = "report.json" if "report" in n else "clip.png"
        (O / name).symlink_to(link)
        r = cli("run", clip, O, *run_args)
        check(f"targets cli 5b: run with OUT/{name} -> {link} writes as today", r.returncode == 0
              and (O / link).is_file(), r.stderr.strip()[-200:])
    O = tmp / "c5b_fr"; O.mkdir(); (O / "fr").symlink_to("frames"); (O / "report.json").symlink_to("fr/r.json")
    r = cli("run", clip, O, *run_args)
    check("targets cli 5b: run with OUT/report.json -> fr/r.json, fr -> frames, writes as today", r.returncode == 0
          and (O / "frames" / "r.json").is_file(), r.stderr.strip()[-200:])

    # palette.json and profile.json are written first, so frames/ must exist before them.
    plain = {n: (tmp / "r0" / n).read_bytes() for n in ("palette.json", "profile.json")}
    plain_frames = {p.name: p.read_bytes() for p in (tmp / "r0" / "frames").iterdir()}
    for n, name, link, lands in (("c5c_pal", "palette.json", "frames/x", "frames/x"),
                                 ("c5c_prof", "profile.json", "frames/x", "frames/x"),
                                 ("c5c_up", "palette.json", "frames/../p.json", "p.json")):
        O = tmp / n; O.mkdir(); (O / name).symlink_to(link)
        r = cli("run", clip, O, *run_args)
        fr = {p.name: p.read_bytes() for p in (O / "frames").iterdir()} if (O / "frames").is_dir() else {}
        extra = {"x"} if lands == "frames/x" else set()
        check(f"targets cli 5c: run with OUT/{name} -> {link} writes it, no traceback", r.returncode == 0
              and "Traceback" not in r.stderr and (O / lands).is_file() and (O / lands).read_bytes() == plain[name]
              and set(fr) == set(plain_frames) | extra and all(fr[k] == v for k, v in plain_frames.items()),
              r.stderr.strip()[-200:])
    for n, link in (("c5c_onframe", f"frames/{first}"), ("c5c_gone", "gone/x")):
        O = tmp / n; O.mkdir(); (O / "palette.json").symlink_to(link)
        refused(f"targets cli 5c: run with OUT/palette.json -> {link} is refused, nothing made",
                ("run", clip, O, *run_args), O)


def overhang_clip(folder, off=0, arm_left=None, arm_right=None, n=12, size=(128, 192)):
    """synthetic_clip's walker moved `off` px right, with an arm out to column `arm_left` on every frame and one out to
    column `arm_right` on odd frames, so registration to synthetic_clip's first frame pushes them off the canvas."""
    w, h = size
    for t in range(n):
        a = canvas(w, h)
        s = 20 * math.sin(2 * math.pi * t / 6)
        a[40:120, 48 + off:80 + off] = (90, 90, 90)
        lx, rx = round(64 - s / 2) + off, round(64 + s / 2) + off
        a[120:168, lx - 8:lx + 8] = (200, 60, 60); a[120:168, rx - 12:rx + 12] = (60, 60, 200)
        a[24:40, 56 + off:72 + off] = (220, 180, 150)
        if arm_left is not None:
            a[60:66, arm_left:48 + off] = (90, 90, 90)
        if arm_right is not None and t % 2:
            a[70:76, 80 + off:arm_right] = (90, 90, 90)
        folder.mkdir(parents=True, exist_ok=True)
        Image.fromarray(a).save(folder / f"f_{t}.png")
    return folder


def test_period_margin_cli(tmp):
    """run --period and --margin: the refusals and their hint, a margin's effect on the frames, the profile coupling."""
    import cliptools
    tmp = tmp / "permargin"; tmp.mkdir()
    plain = synthetic_clip(tmp / "plain")
    anchor = tmp / "anchors" / "start.png"; anchor.parent.mkdir(); Image.open(plain / "f_0.png").save(anchor)
    left = overhang_clip(tmp / "left", off=4, arm_left=2)              # overhangs the left by 13.56 px at scale 1.11
    both = overhang_clip(tmp / "both", off=-2, arm_left=2, arm_right=127)   # first pick over by 6, the worst by 14.44
    k8 = ("--anchor", anchor, "--target-height", 160, "--kcentroid", 8, "--frames", 8, "--erode", 0)

    def refused(name, out, args, want):
        r = cli("run", *args[:1], out, *args[1:])
        check(name, r.returncode == 2 and all(w in r.stderr for w in want) and not out.exists(), r.stderr.strip()[-220:])
        return r.stderr

    err = refused("margin: a left overhang is refused with the margin that fits", tmp / "o1", (left, *k8),
                  ["left side by 14 px", "--margin 16 widens"])
    check("margin: no top or bottom note when only the side overhangs", "does not fix" not in err and "profile" not in err)
    refused("margin: --margin 8 (one step short) is still refused, naming 16", tmp / "o2", (left, *k8, "--margin", 8),
            ["left side by 6 px", "--margin 16 widens"])
    r = cli("run", left, tmp / "o3", *k8, "--margin", 16)
    ok = r.returncode == 0
    if ok:
        _, fr = load_clip(tmp / "o3" / "frames")
        rep = json.loads((tmp / "o3" / "report.json").read_text())
        ok = {f.shape[1] for f in fr} == {(128 + 32) // 8} and rep["params"]["margin"] == 16 \
            and rep["profile"]["working_size"] == [160, 192]
    check("margin: --margin 16 is accepted, frames (128 + 32) / 8 wide", ok, r.stderr.strip()[-200:])
    refused("margin: --margin 4 is not a multiple of the k-centroid step", tmp / "o4", (left, *k8, "--margin", 4),
            ["--margin 4", "step 8"])
    refused("margin: a negative margin is refused", tmp / "o5", (left, *k8, "--margin", -8), ["--margin -8"])
    refused("margin: picks over on both sides get the margin for the larger", tmp / "o6", (both, *k8),
            ["right side by 6 px", "--margin 16 widens"])
    err = refused("margin: a top overhang is refused with no margin hint", tmp / "o7",
                  (plain, "--anchor", anchor, "--target-height", 200, "--kcentroid", 8, "--frames", 8, "--erode", 0),
                  ["top side by"])
    check("margin: the top refusal names no --margin", "--margin" not in err, err.strip()[-160:])
    tall = overhang_clip(tmp / "tall", off=4, arm_left=2)
    err = refused("margin: a side hint with a top overhang says the margin does not fix it", tmp / "o7b",
                  (tall, "--anchor", anchor, "--target-height", 200, "--kcentroid", 8, "--frames", 8, "--erode", 0),
                  ["left side by", "--margin", "does not fix the top"])

    r = cli("run", left, tmp / "o8", "--profile", tmp / "o3" / "profile.json", "--kcentroid", 8, "--frames", 8,
            "--erode", 0, "--margin", 16)
    scales = set()
    if r.returncode == 0:
        scales = {e["scale"] for e in json.loads((tmp / "o8" / "report.json").read_text())["register"]}
    check("margin: a profile made at --margin 16 serves a second run at --margin 16, same scale",
          r.returncode == 0 and scales == {json.loads((tmp / "o3" / "profile.json").read_text())["scale"]},
          r.stderr.strip()[-200:])
    refused("margin: that profile without --margin is refused on working size", tmp / "o9",
            (left, "--profile", tmp / "o3" / "profile.json", "--kcentroid", 8, "--frames", 8, "--erode", 0),
            ["working size 128x192 differs", "[160, 192]"])
    refused("margin: that profile with another margin names it", tmp / "o9b",
            (left, "--profile", tmp / "o3" / "profile.json", "--kcentroid", 8, "--frames", 8, "--erode", 0,
             "--margin", 8), ["widened by --margin 8 to 144x192"])
    r = cli("run", plain, tmp / "p0", *k8)
    check("margin: the plain clip runs without a margin", r.returncode == 0, r.stderr.strip()[-200:])
    refused("margin: with a profile, the hint says to remake it", tmp / "o10",
            (left, "--profile", tmp / "p0" / "profile.json", "--kcentroid", 8, "--frames", 8, "--erode", 0),
            ["--margin 16 widens", "profile remade by run --margin 16"])

    run6 = ("--anchor", anchor, "--target-height", 144, "--kcentroid", 8, "--frames", 8, "--erode", 0)
    refused("period: --period 3 through run is refused (range 4-8)", tmp / "q1", (plain, *run6, "--period", 3),
            ["period 3", "4-8"])
    err = refused("period: --period 6 with --one-shot is refused", tmp / "q2", (plain, *run6, "--period", 6, "--one-shot"),
                  ["one-shot"])
    r = cli("run", plain, tmp / "q3", *run6, "--period", 4)       # the search finds 6
    rep = json.loads((tmp / "q3" / "report.json").read_text()) if r.returncode == 0 else {}
    check("period: --period 4 is used for the picks and the wobble, and recorded", rep.get("cycle", {}).get("period") == 4
          and rep["cycle"].get("period_given") is True and rep["params"]["period"] == 4
          and rep["qc"]["scale_wobble"]["period"] == 4, r.stderr.strip()[-200:])

    # A margin widens the canvas and changes nothing else: frames are the no-margin frames with key-transparent columns.
    base, wide, zero = tmp / "m0", tmp / "m16", tmp / "mz"
    runs = [cli("run", plain, o, *run6, *extra) for o, extra in ((base, ()), (wide, ("--margin", 16)),
                                                                  (zero, ("--margin", 0)))]
    ok = all(r.returncode == 0 for r in runs)
    if ok:
        _, b = load_clip(base / "frames"); _, w = load_clip(wide / "frames"); _, z = load_clip(zero / "frames")
        clear = np.array([255, 0, 255, 0], np.uint8)
        ok = len(b) == len(w) == 8 and all(
            wf.shape[1] == bf.shape[1] + 4 and (wf[:, 2:-2] == bf).all() and (wf[:, :2] == clear).all()
            and (wf[:, -2:] == clear).all() for bf, wf in zip(b, w))
        ok = ok and (base / "palette.json").read_bytes() == (wide / "palette.json").read_bytes()
        zrep = json.loads((zero / "report.json").read_text())
        ok_zero = all((bf == zf).all() for bf, zf in zip(b, z)) and zrep["params"]["margin"] == 0 \
            and (base / "plain.png").read_bytes() == (zero / "plain.png").read_bytes()
        ok_base = "margin" not in json.loads((base / "report.json").read_text())["params"] \
            and "period" not in json.loads((base / "report.json").read_text())["params"]
    check("margin: --margin 16 frames are the plain frames with 2 key-transparent columns each side, same palette", ok,
          [r.stderr.strip()[-120:] for r in runs])
    check("margin: --margin 0 gives the plain run's frames and atlas, and records margin 0", ok and ok_zero)
    check("margin: a run without the options records neither in params", ok and ok_base)
    r = cli("run", plain, tmp / "sm", "--anchor", anchor, "--target-height", 144, "--smooth", "40x48", "--frames", 8,
            "--erode", 0, "--margin", 16)
    ok = r.returncode == 0
    if ok:
        _, sm = load_clip(tmp / "sm" / "frames"); ok = {f.shape[:2] for f in sm} == {(48, 40)}
    check("margin: with --smooth the frames keep the given size", ok, r.stderr.strip()[-200:])

    # The hint's margin is re-measured: a pick still over by float rounding at the first estimate adds a step.
    real = cliptools.register.placement
    def placement(frame, prof, mode, step):
        k = (frame.shape[1] - 128) // 2
        left = 8.0 - k + (1e-9 if k else 0.0)
        return {"pivot": (0, 0), "shift": (0, 0), "over": {"top": -1, "bottom": -1, "left": left, "right": -1}}
    cliptools.register.placement = placement
    try:
        msg = cliptools._canvas_refusal([rgba(128, 192)], ["f_0.png"], {"working_size": [128, 192], "foot": [64, 192],
                                        "head": [64, 24]}, "foot", 8, 0, False)
    finally:
        cliptools.register.placement = real
    check("margin: a hint whose first estimate is still over by rounding names the next step", msg is not None
          and "--margin 16 widens" in msg, msg)

    # The first refusing pick is 1 px over on the left; a later pick is 40 px over on the right, more steps than the
    # re-measure adds, so only the maximum over all picks reaches 40.
    def placement(frame, prof, mode, step):
        k = (frame.shape[1] - 128) // 2
        left, right = (1.0 - k, -1.0) if frame.shape[0] == 192 else (-1.0, 40.0 - k)
        return {"pivot": (0, 0), "shift": (0, 0), "over": {"top": -1, "bottom": -1, "left": left, "right": right}}
    cliptools.register.placement = placement
    try:
        msg = cliptools._canvas_refusal([rgba(128, 192), rgba(128, 191)], ["f_0.png", "f_1.png"],
                                        {"working_size": [128, 192], "foot": [64, 192], "head": [64, 24]}, "foot", 8,
                                        0, False)
    finally:
        cliptools.register.placement = real
    check("margin: the hint covers the worst pick, not the first refusing one", msg is not None
          and msg.startswith("f_0.png: ") and "left side by 1 px" in msg and "--margin 40 widens" in msg, msg)
    del cliptools


def test_refusal_rounding():
    """The refused overhang is rounded up: one case on each side of 0, of 0.5 and of a whole pixel."""
    def msg(v, top=-5.0):
        try:
            return register.refusal("f.png", {"top": top, "bottom": -5.0, "left": v, "right": -5.0})
        except Exception as e:  # noqa: BLE001
            return f"raised {type(e).__name__}: {e}"
    for v, want in ((0.0, None), (-0.3, None), (1e-9, 1), (0.209, 1), (0.4, 1), (0.5, 1), (0.6, 1), (1.0, 1),
                    (1.2, 2), (math.inf, "inf")):
        got = msg(v)
        expect = None if want is None else \
            f"f.png: the registered figure would leave the canvas on the left side by {want} px"
        check(f"refusal: an overhang of {v} px reads {'no refusal' if want is None else f'by {want} px'}",
              got == expect, got)
    got = msg(0.3, top=1.2)
    check("refusal: the worst side is named, rounded up (top 1.2 over left 0.3)",
          got == "f.png: the registered figure would leave the canvas on the top side by 2 px", got)

    import cliptools
    real = cliptools.register.placement
    def placement(frame, prof, mode, step):
        k = (frame.shape[1] - 128) // 2
        return {"pivot": (0, 0), "shift": (0, 0), "over": {"top": -1, "bottom": -1, "left": 0.3 - k, "right": -1}}
    cliptools.register.placement = placement
    try:
        got = cliptools._canvas_refusal([rgba(128, 192)], ["f_0.png"], {"working_size": [128, 192], "foot": [64, 192],
                                        "head": [64, 24]}, "foot", 8, 0, False)
    finally:
        cliptools.register.placement = real
    check("refusal: run's message for 0.3 px over reads by 1 px, then the margin hint", got is not None
          and "left side by 1 px; --margin 8 widens" in got, got)
    del cliptools


FLOAT_FLAGS = {("profile", "--target-height"), ("run", "--target-height"), ("finish", "--hold"), ("run", "--hold"),
               ("palette", "--merge"), ("run", "--merge"), ("atlas", "--fps"), ("run", "--fps"), ("qc", "--tau"),
               ("run", "--tau")}


def test_float_refusal():
    """The predicate at each range's edges, and a walk over the parser for a float flag that skips it."""
    import cliptools
    big = sys.float_info.max
    rows = {"--target-height": ([math.nextafter(1, 0), 0.0, -1.0], [1.0, big]),
            "--fps": ([0.0, -0.0, -1e-9, 5.5e-306, 2000.0, big], [5.6e-306, 10.0, 1999.0, 1999.9999999999998]),
            "--tau": ([-1e-9], [0.0, -0.0, big]),
            "--hold": ([], [-1.0, 0.0, big]),
            "--merge": ([], [-1.0, 0.0, big])}
    for flag, (refused, accepted) in rows.items():
        for v in (math.inf, -math.inf, math.nan, *refused, *accepted):
            try:
                got = cliptools.float_refusal(flag, v)
            except Exception as e:  # noqa: BLE001
                got = e
            want = v in accepted
            check(f"float: {flag} {v!r} is {'accepted' if want else 'refused'}",
                  got is None if want else isinstance(got, str), got)

    subs = next(a for a in cliptools.parser()._actions if isinstance(a.choices, dict)).choices
    found, loose = set(), []
    for cmd, sub in subs.items():
        for a in sub._actions:
            try:
                if a.type is None or not isinstance(a.type("10"), float):
                    continue
            except Exception:  # noqa: BLE001
                continue
            found.add((cmd, a.option_strings[0]))
            check(f"float: {cmd} {a.option_strings[0]} keeps the value it is given", a.type("7.25") == 7.25, a.type("7.25"))
            try:
                a.type("nan"); loose.append((cmd, a.option_strings[0]))
            except argparse.ArgumentTypeError:
                pass
    check("float: the parser's float flags are the ones tested here", found == FLOAT_FLAGS, sorted(found ^ FLOAT_FLAGS))
    check("float: every float flag of the parser refuses nan", found and not loose, loose)


def test_float_flags_cli(tmp):
    """Each float flag of each command: non-finite and out-of-range values end at parsing, with nothing written."""
    tmp = tmp / "floats"; tmp.mkdir()
    clip = synthetic_clip(tmp / "clip")
    anchor = tmp / "anchors" / "start.png"; anchor.parent.mkdir(); Image.open(clip / "f_0.png").save(anchor)
    k8 = ("--kcentroid", 8, "--frames", 6)
    base, matted = tmp / "base", tmp / "matted"
    ok = [cli("run", clip, base, "--anchor", anchor, "--target-height", 144, *k8).returncode, cli("matte", clip, matted).returncode]
    check("floats cli: the inputs are made", ok == [0, 0], ok)
    pal, frames = base / "palette.json", base / "frames"
    run = lambda o: ("run", clip, o / "r", "--anchor", anchor, *k8)
    run_h = lambda o: (*run(o), "--target-height", 144)
    cmds = {("profile", "--target-height"): (lambda o: ("profile", anchor, o / "p.json"), 144, "1 or more"),
            ("run", "--target-height"): (run, 144, "1 or more"),
            ("finish", "--hold"): (lambda o: ("finish", clip, o / "f", "--kcentroid", 8, "--palette", pal), 0.02, "a finite number"),
            ("run", "--hold"): (run_h, 0.02, "a finite number"),
            ("palette", "--merge"): (lambda o: ("palette", o / "p.json", frames), 0.04, "a finite number"),
            ("run", "--merge"): (run_h, 0.04, "a finite number"),
            ("atlas", "--fps"): (lambda o: ("atlas", o / "a", "x", frames), 10, "below 2000"),
            ("run", "--fps"): (run_h, 10, "below 2000"),
            ("qc", "--tau"): (lambda o: ("qc", matted, "--anchor", anchor), 0.08, "0 or more"),
            ("run", "--tau"): (run_h, 0.08, "0 or more")}
    check("floats cli: every float flag has a command here", set(cmds) == FLOAT_FLAGS)
    n = 0

    def call(args):
        nonlocal n
        n += 1
        o = tmp / f"o{n}"; o.mkdir()
        try:
            return o, subprocess.run([sys.executable, str(HERE / "cliptools.py"), *map(str, args(o))], capture_output=True,
                                     text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return o, subprocess.CompletedProcess([], "timeout", "", "")

    def refused(name, args, flag, text, wanted):
        o, r = call(lambda o: (*args(o), f"{flag}={text}"))
        check(name, r.returncode == 2 and f"argument {flag}: {text}: must be" in r.stderr and wanted in r.stderr
              and "Traceback" not in r.stderr and r.stdout == "" and not list(o.iterdir()),
              (r.returncode, sorted(p.name for p in o.iterdir()), r.stderr.strip()[-160:]))

    bounds = {"--target-height": ("0.99", "0"), "--fps": ("2000", "0", "-1"), "--tau": ("-1e-9",)}
    for (cmd, flag), (args, plain, wanted) in cmds.items():
        o, r = call(lambda o: (*args(o), f"{flag}={plain}"))
        check(f"floats cli: {cmd} {flag}={plain} is accepted", r.returncode == 0 and (cmd == "qc" or any(o.iterdir())),
              r.stderr.strip()[-160:])
        for text in ("inf", "-inf", "nan", *bounds.get(flag, ())):
            refused(f"floats cli: {cmd} {flag}={text} is refused at parsing", args, flag, text, wanted)

    o, r = call(lambda o: ("profile", anchor, o / "p.json", "--target-height=1"))
    check("floats cli: profile --target-height=1 is accepted", r.returncode == 0 and (o / "p.json").is_file(), r.stderr[-160:])
    o, r = call(lambda o: (*run(o), "--target-height=1"))
    check("floats cli: run --target-height=1 passes the parser (the matte then finds no figure)", r.returncode == 2
          and "argument" not in r.stderr and "cleared the whole frame" in r.stderr, r.stderr.strip()[-160:])
    for cmd, sheet in (("atlas", "a/x.json"), ("run", "r/clip.json")):
        o, r = call(lambda o: (*cmds[cmd, "--fps"][0](o), "--fps=1999"))
        dur = {f["duration"] for f in json.loads((o / sheet).read_text())["frames"].values()} if (o / sheet).is_file() else None
        check(f"floats cli: {cmd} --fps=1999 is accepted, 1 ms a frame", r.returncode == 0 and dur == {1}, (dur, r.stderr[-160:]))
    for cmd in ("qc", "run"):
        o, r = call(lambda o: (*cmds[cmd, "--tau"][0](o), "--tau=0"))
        check(f"floats cli: {cmd} --tau=0 is accepted", r.returncode == 0, r.stderr[-160:])

    atlas_args = cmds["atlas", "--fps"][0]
    refused("floats cli: a number too large for a float is refused as typed", atlas_args, "--fps", "1e999", "below 2000")
    o, r = call(lambda o: (*atlas_args(o), "--fps=abc"))
    check("floats cli: a word keeps argparse's message", r.returncode == 2 and not list(o.iterdir())
          and "argument --fps: invalid float value: 'abc'" in r.stderr, r.stderr.strip()[-160:])
    refused("floats cli: run with --profile refuses --target-height=0 too",
            lambda o: ("run", clip, o / "r", "--profile", base / "profile.json", *k8), "--target-height", "0", "1 or more")


# --- still pictures ------------------------------------------------------------------------------------------------

LIT, DIM = (230, 110, 220), (150, 90, 145)      # key excess 110 and 55
GREY = (128, 128, 128)


def ground(w, h, a=LIT, b=DIM):
    """A ground shaded from `a` at the top left to `b` at the bottom right."""
    y, x = np.mgrid[0:h, 0:w]
    t = ((x / (w - 1) + y / (h - 1)) / 2)[..., None]
    return np.array(a, float) * (1 - t) + np.array(b, float) * t


def disc(w, h, cx, cy, r):
    """An antialiased disc's true alpha."""
    y, x = np.mgrid[0:h, 0:w]
    return np.clip(r - np.hypot(x - cx, y - cy) + 0.5, 0, 1)


def over(alpha, colour, under):
    return alpha[..., None] * np.array(colour, float) + (1 - alpha[..., None]) * under


def picture(alpha, colour, under):
    return np.round(over(alpha, colour, under)).astype(np.uint8)


def test_still():
    W = 512
    G = ground(W, W)
    dots = disc(W, W, 90, 430, 4) + disc(W, W, 440, 80, 4)
    truth = disc(W, W, 256, 256, 110) + dots
    src = picture(truth, GREY, G)
    leans = [int(still.key_excess(np.array([[c]], int), k)[0, 0]) for k, c in
             (("magenta", (200, 10, 150)), ("magenta", (150, 10, 200)), ("green", (30, 200, 70)), ("green", (70, 200, 30)),
              ("blue", (30, 70, 200)), ("blue", (70, 30, 200)))]
    check("still: key excess is measured against the nearer channel", leans == [140, 140, 130, 130, 130, 130], leans)
    msg = raises(still.cut, src, "magenta")
    check("still: a ring shaded to half its excess is all ground", msg is None, msg)
    if msg:
        return
    out, rep = still.cut(src, "magenta")
    A = out[..., 3] / 255
    rim = (truth > 0.02) & (truth < 0.98)
    err = np.abs(A - truth)[rim].mean() * 255
    check("still: a disc's rim keeps its true alpha within 12 of 255", err <= 12, round(err, 1))
    partial = (out[..., 3] > 8) & (out[..., 3] < 247)
    check("still: the rim is partial, not hard", (partial & rim).sum() >= 100, int((partial & rim).sum()))
    far = still.ndimage.distance_transform_edt(truth == 0) > 3
    check("still: shaded ground is alpha 0 from its lit corner to its dim one", out[..., 3][far].max() == 0,
          int(out[..., 3][far].max()))
    check("still: the disc's inside is opaque", out[..., 3][truth == 1].min() == 255, int(out[..., 3][truth == 1].min()))
    kept = [A[y - 6:y + 7, x - 6:x + 7].sum() / truth[y - 6:y + 7, x - 6:x + 7].sum() for x, y in ((90, 430), (440, 80))]
    check("still: small separate dots are kept", min(kept) > 0.85, [round(float(k), 2) for k in kept])
    yellow = np.full((W, W, 3), (235, 200, 60), float)
    got, want = over(A, (0, 0, 0), yellow) + A[..., None] * out[..., :3], over(truth, GREY, yellow)
    worst = np.abs(got - want).max()
    check("still: laid over yellow, no pixel is more than 24 from the true composite", worst <= 24, round(float(worst), 1))

    spill = still.key_excess(out[..., :3].astype(int), "magenta")[out[..., 3] > 0].max()
    check("still: no kept pixel leans to the key", spill <= 1, int(spill))
    clear = out[..., 3] == 0
    near = clear & (still.ndimage.distance_transform_edt(clear) <= 7.5) & (truth == 0)
    off = np.abs(out[..., :3][near].astype(int) - 128).max()
    check("still: clear pixels beside the subject carry its colour", near.sum() > 1000 and off <= 16, int(off))
    im = Image.fromarray(out)
    half = np.dstack([np.asarray(im.convert("RGB").resize((W // 2, W // 2), Image.BOX)),
                      np.asarray(im.getchannel("A").resize((W // 2, W // 2), Image.BOX))]).astype(int)
    fringe = still.key_excess(half, "magenta")[half[..., 3] >= 32].max()
    check("still: halving colour and alpha apart brings in no key colour", fringe <= 12, int(fringe))

    flat = np.full((W, W, 3), (160, 95, 152), float)            # excess 57
    ring = disc(W, W, 256, 256, 120) - disc(W, W, 256, 256, 60)
    r = still.cut(picture(ring, GREY, flat), "magenta")[0][..., 3]
    hole = disc(W, W, 256, 256, 57) == 1
    old = matte.matte(picture(ring, GREY, flat), "magenta")[..., 3]
    check("still: ground a ring encloses is cleared at an excess of 57", r[hole].max() == 0 and old[hole].min() == 255,
          (int(r[hole].max()), int(old[hole].min())))

    pane = np.zeros((W, W)); pane[156:356, 156:356] = 0.4
    p, prep = still.cut(picture(pane, (200, 220, 230), G), "magenta")
    inner = p[170:342, 170:342, 3] / 255
    check("still: a pale pane at 0.4 stays within 0.08 of it", np.abs(inner - 0.4).max() <= 0.08,
          (round(float(inner.min()), 3), round(float(inner.max()), 3)))
    off = np.abs(p[170:342, 170:342, :3].astype(int) - (200, 220, 230)).max()
    check("still: the pane has its own colour, not the ground's mixed in", off <= 25, int(off))
    a = p[..., 3].astype(int)
    solid, cleared = a > 8, a <= 8
    deep = still.ndimage.distance_transform_edt(solid) > 6
    part = solid & (a < 247)
    check("still: the report's shares are the picture's own", abs(prep["clear"] - cleared.mean()) < 1e-4
          and abs(prep["partial"] - part.mean()) < 1e-4 and abs(prep["opaque"] - (a >= 247).mean()) < 1e-4, prep)
    check("still: inner_partial is high for a pane and 0 for a solid disc",
          abs(prep["inner_partial"] - (part & deep).sum() / solid.sum()) < 1e-4 and prep["inner_partial"] > 0.8
          and rep["inner_partial"] == 0, (prep["inner_partial"], rep["inner_partial"]))
    check("still: the report names the ground it measured", rep["key"] == "magenta" and rep["ground"]["ring_share"] == 1
          and 55 <= rep["ground"]["median_excess"] <= 110 and rep["ground"]["spread"] > 20, rep["ground"])

    x = np.arange(W)
    dip = np.clip(1 - np.abs(x - 256) / 30, 0, 1) * 0.4        # 60 px wide, down to 0.6 of the ground
    shadow = G * (1 - dip)[:, None, None]
    block = np.zeros((W, W)); block[60:140, 60:140] = 1
    s = still.cut(picture(block, GREY, shadow), "magenta")[0][..., 3]
    check("still: a soft shadow is cleared with the ground", s[200:312].max() == 0, int(s[200:312].max()))

    hard = G.copy(); hard[330:] *= 0.6
    s = still.cut(picture(block, GREY, hard), "magenta")[0][..., 3]
    check("still: a shadow with a hard edge is cleared, the edge too", s[200:].max() == 0, int(s[200:].max()))
    mirror = picture(disc(W, W, 256, 256, 110), (12, 12, 12), G)
    mirror[216:296, 216:296] = np.round(G[216:296, 216:296] * 0.4)
    m = still.cut(mirror, "magenta")[0][..., 3]
    check("still: a dark surface that reflects the ground is not taken for its shadow", m[220:292, 220:292].min() > 100,
          int(m[220:292, 220:292].min()))
    core = disc(W, W, 256, 256, 100) == 1
    skin = still.cut(picture(disc(W, W, 256, 256, 110), (210, 170, 182), flat), "magenta")[0]      # excess 12
    check("still: a slight lean is opaque and its colour untouched inside", skin[..., 3][core].min() == 255
          and np.abs(skin[..., :3][core].astype(int) - (210, 170, 182)).max() <= 1, skin[256, 256].tolist())
    skinned = picture(disc(W, W, 256, 256, 110), (210, 170, 182), flat)
    bare, brep = still.cut(skinned, "magenta", strip_lean=True)
    check("still: strip_lean takes that lean out, leaves the alpha, and is in the report",
          np.abs(bare[..., :3][core].astype(int) - (198, 170, 170)).max() <= 1 and (bare[..., 3] == skin[..., 3]).all()
          and brep["strip_lean"] is True and rep["strip_lean"] is False, bare[256, 256].tolist())

    lines = np.zeros((W, W))
    for k, wide in enumerate((2, 3, 2, 3)):
        at = 100 + 80 * k + 0.5 * (k % 2)
        lines[60:450] = np.maximum(lines[60:450], np.clip(wide / 2 - np.abs(x - at) + 0.5, 0, 1))
    ln = still.cut(picture(lines, (0, 0, 0), G), "magenta")[0][..., 3] / 255
    check("still: black lines 2 and 3 px wide keep 85% of their alpha", ln.sum() >= 0.85 * lines.sum(),
          round(float(ln.sum() / lines.sum()), 3))
    dark = np.zeros((W, W)); dark[150:350, 150:350] = 1
    b = still.cut(picture(dark, (20, 18, 20), G), "magenta")[0][..., 3]
    check("still: a broad near-black block stays opaque", b[152:348, 152:348].min() == 255, int(b[152:348, 152:348].min()))

    for key, colour, dim in (("green", (80, 200, 100), (60, 150, 80)), ("blue", (70, 100, 210), (55, 80, 150))):
        u = ground(W, W, colour, dim)
        got = still.cut(picture(truth, GREY, u), key)[0][..., 3] / 255
        check(f"still: the same disc is cut from {key}", np.abs(got - truth)[rim].mean() * 255 <= 12 and got[far].max() == 0,
              round(float(np.abs(got - truth)[rim].mean() * 255), 1))
    check("still: an unknown key is refused", "unknown key" in (raises(still.cut, src, "cyan") or ""))


def test_still_refusals():
    W = 512
    none = np.zeros((W, W))
    small = disc(W, W, 256, 256, 60)

    def on(excess):
        return np.full((W, W, 3), (120 + excess, 120, 120 + excess), float)
    msg = raises(still.cut, picture(small, GREY, on(29)), "magenta")
    check("still refusal: a ground with an excess of 29 is not the key, and is named", msg and "not magenta" in msg
          and "rgb(149, 120, 149)" in msg, msg)
    check("still refusal: an excess of 30 is accepted", raises(still.cut, picture(small, GREY, on(30)), "magenta") is None)
    msg = raises(still.cut, np.full((W, W, 3), 255, np.uint8), "magenta")
    check("still refusal: a white ground is refused", msg and "rgb(255, 255, 255)" in msg, msg)

    def ports(n, half):
        p = none.copy(); p[150:362, 150:362] = 1
        for k, (r, c) in enumerate(((slice(0, 256), slice(256 - half, 256 + half)), (slice(256, W), slice(256 - half, 256 + half)),
                                    (slice(256 - half, 256 + half), slice(0, 256)), (slice(256 - half, 256 + half), slice(256, W)))):
            if k < n:
                p[r, c] = 1
        return picture(p, GREY, on(90))
    msg = raises(still.cut, ports(4, 48), "magenta")
    check("still refusal: a shape with four ports to the frame is refused, with the share", msg and "touches the frame" in msg
          and "%" in msg, msg)
    check("still refusal: it is accepted at a ring share of 0.7", raises(still.cut, ports(4, 48), "magenta", 0.7) is None)
    share = still.cut(ports(1, 48), "magenta")[1]["ground"]["ring_share"]
    check("still refusal: one port leaves enough ground", 0.9 <= share < 1, share)
    msg = raises(still.cut, picture(none, GREY, on(90)), "magenta")
    check("still refusal: a picture of nothing but ground is refused", msg and "nothing is left" in msg, msg)
    check("still refusal: 15 px a side is too small, 16 is not", "too small" in (raises(still.cut, picture(
        disc(15, 15, 7, 7, 2), GREY, on(90)[:15, :15]), "magenta") or "") and raises(still.cut, picture(
            disc(16, 16, 8, 8, 2), GREY, on(90)[:16, :16]), "magenta") is None)
    for w, h, r in ((90, 60, 14), (1024, 512, 110)):
        t = disc(w, h, w / 2, h / 2, r)
        got = still.cut(picture(t, GREY, ground(w, h)), "magenta")[0][..., 3] / 255
        check(f"still: a {w}x{h} picture is cut", got.shape == (h, w) and np.abs(got - t).mean() < 0.01,
              round(float(np.abs(got - t).mean()), 4))


def test_still_cli(tmp):
    d = tmp / "still"; d.mkdir()
    src = d / "in.png"
    Image.fromarray(picture(disc(200, 200, 100, 100, 50), GREY, ground(200, 200))).save(src)
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    r = cli("still", src, d / "out.png", "--key", "magenta")
    rep = json.loads((d / "out.cutout.json").read_text()) if (d / "out.cutout.json").is_file() else {}
    with Image.open(d / "out.png") as im:
        check("still cli: writes an RGBA PNG", r.returncode == 0 and im.mode == "RGBA" and im.getextrema()[3] == (0, 255), r.stderr)
    check("still cli: the report beside it carries the key and the input's sha256", rep.get("key") == "magenta"
          and rep.get("input_sha256") == before and json.loads(r.stdout) == rep, rep)
    check("still cli: the input is unchanged", hashlib.sha256(src.read_bytes()).hexdigest() == before)

    see = d / "see.png"
    im = Image.open(src).convert("RGBA"); im.putpixel((0, 0), (0, 0, 0, 254)); im.save(see)
    (d / "words.png").write_text("not a picture")
    white = d / "white.png"; Image.new("RGB", (200, 200), "white").save(white)
    os.symlink(src, d / "link.png")
    (d / "taken.cutout.json").mkdir()
    cases = [("an input with one see-through pixel", (see, "x.png"), "already has transparency"),
             ("a white ground", (white, "x.png"), "not magenta"),
             ("a file that is not a picture", (d / "words.png", "x.png"), "not a picture"),
             ("an input that is not there", (d / "gone.png", "x.png"), "not a picture"),
             ("the input as the output", (src, "in.png"), "it reads"),
             ("a link to the input as the output", (src, "link.png"), "it reads"),
             ("an output that is not a PNG", (src, "x.webp"), "name it .png"),
             ("a report path that is a folder", (src, "taken.png"), "is a folder")]
    names = sorted(p.name for p in d.iterdir())
    for what, (i, o), say in cases:
        r = cli("still", i, d / o, "--key", "magenta")
        check(f"still cli: refuses {what}, writing nothing", r.returncode == 2 and say in r.stderr
              and sorted(p.name for p in d.iterdir()) == names and hashlib.sha256(src.read_bytes()).hexdigest() == before,
              r.stderr.strip()[-200:])
    for v, ok in (("0", False), ("1.01", False), ("nan", False), ("1", True)):
        r = cli("still", src, d / f"ring{v}.png", "--key", "magenta", "--min-ring", v)
        check(f"still cli: --min-ring {v} is {'accepted' if ok else 'refused'}", (r.returncode == 0) == ok and ("must be a share" in r.stderr) != ok
              and (d / f"ring{v}.png").exists() == ok, r.stderr.strip()[-120:])
    ports = disc(200, 200, 100, 100, 50); ports[80:120] = 1; ports[:, 80:120] = 1
    Image.fromarray(picture(ports, GREY, ground(200, 200))).save(d / "ports.png")
    r, r7 = (cli("still", d / "ports.png", d / "p.png", "--key", "magenta", *more) for more in ((), ("--min-ring", "0.7")))
    check("still cli: --min-ring 0.7 lets a four-port shape through", r.returncode == 2 and "touches the frame" in r.stderr
          and r7.returncode == 0 and json.loads(r7.stdout)["min_ring"] == 0.7, r7.stderr.strip()[-160:])
    r = cli("still", src, d / "bare.png", "--key", "magenta", "--strip-lean")
    check("still cli: --strip-lean reaches the keyer", r.returncode == 0 and json.loads(r.stdout)["strip_lean"] is True
          and rep["strip_lean"] is False, r.stderr.strip()[-160:])
    r = cli("matte", d, tmp / "m", "--key", "blue")
    check("still cli: the clip commands keep their two keys", r.returncode == 2 and "invalid choice" in r.stderr)


def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        test_vendor()
        test_invariants()
        test_matte()
        test_cycle()
        test_register(tmp)
        test_register_band(tmp)
        test_refusal_rounding()
        test_float_refusal()
        test_float_flags_cli(tmp)
        test_finish()
        test_atlas(tmp)
        test_qc(tmp)
        test_safety(tmp)
        test_write_paths(tmp)
        test_cli(tmp)
        test_test_findings(tmp)
        test_write_paths_cli(tmp)
        test_read_paths(tmp)
        test_read_paths_cli(tmp)
        test_name_paths(tmp)
        test_name_paths_cli(tmp)
        test_folder_paths(tmp)
        test_folder_paths_cli(tmp)
        test_residual_paths(tmp)
        test_residual_paths_cli(tmp)
        test_period_margin_cli(tmp)
        test_target_paths(tmp)
        test_target_paths_cli(tmp)
        test_still()
        test_still_refusals()
        test_still_cli(tmp)
    failed = _results.count(False)
    print(f"\n{len(_results) - failed}/{len(_results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
