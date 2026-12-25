#!/usr/bin/env python3
"""cliptools: matting, frame picking, registration, finishing, atlas and QC for clips generated on a key colour.

Subcommands (each prints a JSON report; `-h` on any for its options):
  matte    CLIP OUT          key-colour matte of every frame
  cycle    MATTED            loop period and gait-phase picks
  profile  ANCHOR OUT.json   character profile: one scale, foot and head pivots
  register MATTED OUT        scale and align frames to a profile
  finish   REGISTERED OUT    downscale, re-key, erode (and assign a palette)
  palette  OUT.json FOLDER.. one character palette over finished clips
  atlas    OUT NAME FOLDER.. grid sheet and descriptor, one row per finished clip
  qc       MATTED            flicker, colours absent from an anchor, scale wobble, foot slide
  still    PICTURE OUT.png   soft cut-out of one generated still, with a report beside it
  run      CLIP OUT          matte -> cycle -> register -> finish -> palette -> atlas, with qc
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import atlas
import cycle
import finish
import matte
import qc
import register
import still
from clipio import ClipError, is_matted, load_clip, save_frames, sha256
from safety import may_write, may_write_file, may_write_under
from vendor.comfy_sprite_lab import palette as palettes


def _has_duration(fps):
    return fps > 0 and math.isfinite(1000 / fps) and round(1000 / fps) >= 1


# Each float flag's range, and the condition a finite value must meet to be in it.
FLOAT_RANGES = {
    "--target-height": ("a finite number, 1 or more", lambda v: v >= 1),
    "--hold": ("a finite number", lambda v: True),
    "--merge": ("a finite number", lambda v: True),
    "--fps": ("a finite number above 0 and below 2000 (a frame lasts 1000 / fps ms, rounded: a finite 1 or more)",
              _has_duration),
    "--tau": ("a finite number, 0 or more", lambda v: v >= 0),
}


def float_refusal(flag, v):
    """Why `flag` cannot take the float `v`, or None when it can."""
    wanted, in_range = FLOAT_RANGES[flag]
    return None if math.isfinite(v) and in_range(v) else f"must be {wanted}"


def _float_arg(ap, flag, **kw):
    """A float option whose value `float_refusal` checks while parsing, before any command code runs."""
    def parse(text):
        v = float(text)
        reason = float_refusal(flag, v)
        if reason:
            raise argparse.ArgumentTypeError(f"{text}: {reason}")
        return v
    parse.__name__ = "float"                  # argparse prints it for a word that is not a number
    ap.add_argument(flag, type=parse, **kw)


def _key_args(ap):
    ap.add_argument("--key", default="magenta", choices=sorted(matte.KEYS))
    ap.add_argument("--loose", type=int, default=35, help="loose band: key excess removed where border-connected")
    ap.add_argument("--tight", type=int, default=70, help="tight band: key excess removed everywhere")


def _down_args(ap):
    ap.add_argument("--kcentroid", type=int, metavar="F", help="pixel-art downscale by an integer factor F")
    ap.add_argument("--smooth", metavar="WxH", help="smooth (LANCZOS) downscale to a size")
    ap.add_argument("--erode", type=int, default=1, help="pixels to erode at the final scale (0 = off)")


def _down(a):
    if bool(a.kcentroid) == bool(a.smooth):
        raise ClipError("give exactly one of --kcentroid F or --smooth WxH")
    if a.kcentroid:
        return {"mode": "kcentroid", "f": a.kcentroid, "size": None, "step": a.kcentroid}
    w, h = (int(v) for v in a.smooth.lower().split("x"))
    return {"mode": "smooth", "f": None, "size": (w, h), "step": 1}


def _guard(out, protected, targets=None, reads=(), makes=(), file=False):
    if file:
        ok, reason = may_write_file(out, protected, reads)
    elif targets is None:
        ok, reason = may_write(out, protected, reads)
    else:
        ok, reason = may_write_under(out, targets, protected, reads, makes)
    if not ok:
        raise ClipError(f"refusing to write: {reason}")


def _matted(folder, a=None):
    paths, frames = load_clip(folder)
    if not is_matted(frames):
        if a is None:
            raise ClipError(f"{folder}: frames are not matted; run `matte` first")
        frames = matte.matte_clip(frames, a.key, a.loose, a.tight, a.despill, [p.name for p in paths])
    return paths, frames


def _anchor_matted(path, a):
    im = np.asarray(Image.open(path).convert("RGBA")).copy()
    if (im[..., 3] < 255).any():
        return im
    return matte.matte(im, a.key, a.loose, a.tight, a.despill, str(path))


def _mode(a):
    return a.mode or ("foot" if a.view == "side" else "head")


def _widen(rgba, margin):
    """`margin` transparent columns added on the left and the right."""
    return np.pad(rgba, ((0, 0), (margin, margin), (0, 0))) if margin else rgba


def _canvas_refusal(frames, names, prof, mode, step, margin, profile_given):
    """The first refusing frame's message for leaving the canvas, or None. A left or right refusal names the smallest
    `--margin`, a multiple of `step`, at which no frame leaves the left or right side."""
    overs = [register.placement(f, prof, mode, step)["over"] for f in frames]
    first = next((i for i, (n, o) in enumerate(zip(names, overs)) if register.refusal(n, o)), None)
    if first is None:
        return None
    msg = register.refusal(names[first], overs[first])
    if max(overs[first], key=overs[first].get) not in ("left", "right"):
        return msg
    need = margin + step * math.ceil(max(max(o["left"], o["right"]) for o in overs) / step)
    for _ in range(3):                    # re-measured at `need`, so float rounding cannot leave a pick over by 1e-15
        k = need - margin
        wide = {**prof, "working_size": [prof["working_size"][0] + 2 * k, prof["working_size"][1]],
                "foot": [prof["foot"][0] + k, prof["foot"][1]], "head": [prof["head"][0] + k, prof["head"][1]]}
        if all(max(o["left"], o["right"]) <= 0
               for o in (register.placement(_widen(f, k), wide, mode, step)["over"] for f in frames)):
            break
        need += step
    msg += f"; --margin {need} widens the canvas enough"
    if profile_given:
        msg += f", with a profile remade by run --margin {need}"
    rows = sorted({side for o in overs for side in ("top", "bottom") if o[side] > 0})
    if rows:
        msg += f" (a margin does not fix the {' and '.join(rows)} overhang)"
    return msg


def cmd_matte(a):
    _guard(a.out, [a.clip])
    paths, frames = load_clip(a.clip)
    out = matte.matte_clip(frames, a.key, a.loose, a.tight, a.despill, [p.name for p in paths])
    _guard(a.out, [a.clip], [Path(a.out) / p.name for p in paths], paths)
    save_frames(out, a.out, [p.name for p in paths])
    return {"frames": len(out), "key": a.key, "loose": a.loose, "tight": a.tight, "despill": a.despill, "out": a.out}


def cmd_cycle(a):
    _, frames = _matted(a.clip)
    return cycle.pick(frames, a.frames, not a.one_shot, a.view)


def cmd_profile(a):
    _guard(a.out, [Path(a.anchor).parent], reads=[a.anchor], file=True)
    prof = register.build_profile(_anchor_matted(a.anchor, a), a.anchor, a.target_height, a.key)
    register.save_profile(prof, a.out)
    return prof


def cmd_register(a):
    prof = register.load_profile(a.profile)
    _guard(a.out, [a.clip, Path(prof["anchor"]).parent])
    paths, frames = _matted(a.clip)
    out, shifts = [], []
    for p, f in zip(paths, frames):
        r, rep = register.register(f, prof, a.mode, a.step, p.name)
        out.append(r); shifts.append(rep)
    _guard(a.out, [a.clip, Path(prof["anchor"]).parent], [Path(a.out) / p.name for p in paths],
           [*paths, a.profile, prof["anchor"]])
    save_frames(out, a.out, [p.name for p in paths])
    return {"profile": a.profile, "mode": a.mode, "step": a.step, "frames": shifts}


def cmd_finish(a):
    _guard(a.out, [a.clip])
    d = _down(a)
    paths, frames = load_clip(a.clip)
    out = [finish.finish(f, a.key, a.loose, a.tight, d["mode"], d["f"], d["size"], a.erode, p.name)
           for p, f in zip(paths, frames)]
    if a.palette:
        out = finish.assign(out, palettes.load(a.palette), a.hold)
    _guard(a.out, [a.clip], [Path(a.out) / p.name for p in paths], [*paths, *([a.palette] if a.palette else [])])
    save_frames(out, a.out, [p.name for p in paths])
    return {"frames": len(out), "downscale": {k: v for k, v in d.items() if k != "step"}, "erode": a.erode,
            "palette": a.palette, "hold": a.hold}


def cmd_palette(a):
    _guard(a.out, a.clips, file=True)
    clips = [load_clip(c) for c in a.clips]
    pal = finish.build_palette([frames for _, frames in clips], a.colors, a.merge)
    _guard(a.out, a.clips, reads=[p for paths, _ in clips for p in paths], file=True)
    palettes.save(pal, a.out)
    return {"colours": len(pal), "out": a.out}


def cmd_atlas(a):
    _guard(a.out, a.clips)
    clips = [load_clip(c) for c in a.clips]
    rows = [frames for _, frames in clips]
    names = a.names.split(",") if a.names else [Path(c).name for c in a.clips]
    pal = palettes.load(a.palette) if a.palette else None
    reads = [p for paths, _ in clips for p in paths] + ([a.palette] if a.palette else [])
    _guard(a.out, a.clips, atlas.outputs(a.out, a.name, pal is not None), reads)
    atlas.build(rows, names, a.out, a.name, a.fps, pal)
    return {"rows": len(rows), "out": a.out}


def cmd_qc(a):
    paths, frames = _matted(a.clip)
    qc.check_frames(frames, [p.name for p in paths])
    rep = {"flicker": qc.flicker(frames, not a.one_shot), "wobble": qc.wobble(frames, a.period),
           "foot_slide": qc.foot_slide(frames)}
    if a.anchor:
        rep["absent_colours"] = qc.absent_colours(frames, _anchor_matted(a.anchor, a), a.tau)
    return rep


def _share_arg(text):
    v = float(text)
    if not 0 < v <= 1:
        raise argparse.ArgumentTypeError(f"{text}: must be a share above 0 and up to 1")
    return v


def cmd_still(a):
    src, out = Path(a.picture), Path(a.out)
    report = out.with_name(out.stem + ".cutout.json")
    if out.suffix.lower() != ".png":
        raise ClipError(f"{out}: the cut-out is a PNG, so name it .png")
    for path in (out, report):
        _guard(path, [], reads=[src], file=True)
    try:
        with Image.open(src) as im:
            rgba = np.asarray(im.convert("RGBA"))
    except OSError as e:
        raise ClipError(f"{src}: not a picture that can be read ({e})")
    if (rgba[..., 3] < 255).any():
        raise ClipError(f"{src}: already has transparency ({(rgba[..., 3] < 255).mean():.1%} of its pixels)")
    cutout, rep = still.cut(rgba[..., :3], a.key, a.min_ring, str(src), a.strip_lean)
    rep = {"input": str(src), "input_sha256": sha256(src), "output": str(out), "min_ring": a.min_ring, **rep}
    Image.fromarray(cutout, "RGBA").save(out)
    report.write_text(json.dumps(rep, indent=1) + "\n")
    return rep


def cmd_run(a):
    d = _down(a)
    margin = a.margin or 0
    if margin < 0 or margin % d["step"]:
        raise ClipError(f"--margin {margin}: give 0 or more, a multiple of the downscale step {d['step']}")
    prof = None
    if a.profile and (a.anchor or a.target_height):
        raise ClipError("give --profile, or --anchor with --target-height, not both")
    if a.profile:
        prof = register.load_profile(a.profile, a.key)
        anchor_path = Path(prof["anchor"])
    elif a.anchor and a.target_height:
        anchor_path = Path(a.anchor)
    else:
        raise ClipError("give --profile, or --anchor with --target-height")
    _guard(a.out, [a.clip, anchor_path.parent])
    paths, raw = load_clip(a.clip)
    names = [p.name for p in paths]
    matted = matte.matte_clip(raw, a.key, a.loose, a.tight, a.despill, names)
    qc.check_frames(matted, names)
    if prof is None:
        prof = register.build_profile(_widen(_anchor_matted(anchor_path, a), margin), anchor_path, a.target_height,
                                      a.key)
    H, W = matted[0].shape[:2]
    if [W + 2 * margin, H] != prof["working_size"]:
        widened = f" widened by --margin {margin} to {W + 2 * margin}x{H}" if margin else ""
        raise ClipError(f"{a.clip}: working size {W}x{H}{widened} differs from the profile's {prof['working_size']}")
    cyc = cycle.pick(matted, a.frames, not a.one_shot, a.view, a.period)
    mode = _mode(a)
    picked = [_widen(matted[i], margin) for i in cyc["picks"]]
    msg = _canvas_refusal(picked, [names[i] for i in cyc["picks"]], prof, mode, d["step"], margin, bool(a.profile))
    if msg:
        raise ClipError(msg)
    registered, shifts = [], []
    for f, i in zip(picked, cyc["picks"]):
        r, rep = register.register(f, prof, mode, d["step"], names[i])
        registered.append(r); shifts.append({"frame": names[i], **rep})
    finished = [finish.finish(f, a.key, a.loose, a.tight, d["mode"], d["f"], d["size"], a.erode, names[i])
                for f, i in zip(registered, cyc["picks"])]
    out = Path(a.out)
    if a.palette:
        pal, pal_path = palettes.load(a.palette), a.palette
    else:
        pal, pal_path = finish.build_palette([finished], a.colors, a.merge), str(out / "palette.json")
    final = finish.assign(finished, pal, a.hold)
    anchor_rgba = _anchor_matted(anchor_path, a)
    period = cyc["period"] if not cyc["fell_back"] else None
    report = {
        "params": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(a).items()
                   if k != "func" and not (k in ("period", "margin") and v is None)},
        "mode": mode,
        "cycle": cyc,
        "profile": prof,
        "register": shifts,
        "palette": {"path": pal_path, "colours": int(len(pal))},
        "qc": {
            "scale_wobble": {"stage": "matted clip frames, before picking and registration", **qc.wobble(matted, period)},
            "foot_slide": {"stage": "matted clip frames, before picking and registration", **qc.foot_slide(matted)},
            "absent_colours": {"stage": "matted picked frames at working resolution",
                               **qc.absent_colours([matted[i] for i in cyc["picks"]], anchor_rgba, a.tau)},
            "flicker": {"stage": "finished, palette-assigned frames", **qc.flicker(final, not a.one_shot)},
        },
    }
    name = a.name or Path(a.clip).name
    frame_names = [f"{k:02d}_{names[i]}" for k, i in enumerate(cyc["picks"])]
    targets = ([] if a.palette else [Path(pal_path)]) + ([] if a.profile else [out / "profile.json"])
    targets += [out / "frames", *(out / "frames" / n for n in frame_names), *atlas.outputs(out, name, True),
                out / "report.json"]
    reads = [*paths, anchor_path, *([a.profile] if a.profile else []), *([a.palette] if a.palette else [])]
    _guard(out, [a.clip, anchor_path.parent], targets, reads, [out / "frames"])
    # Everything above can refuse; nothing is written until it has all passed.
    out.mkdir(parents=True, exist_ok=True)
    (out / "frames").mkdir(exist_ok=True)      # before any file: the guard let a link into frames/ count it as made
    if not a.palette:
        palettes.save(pal, pal_path)
    if not a.profile:
        register.save_profile(prof, out / "profile.json")
    save_frames(final, out / "frames", frame_names)
    atlas.build([final], [name], out, name, a.fps, pal)
    (out / "report.json").write_text(json.dumps(report, indent=1))
    return report


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("matte"); s.add_argument("clip"); s.add_argument("out"); _key_args(s)
    s.add_argument("--despill", type=int, default=2); s.set_defaults(func=cmd_matte)

    s = sub.add_parser("cycle"); s.add_argument("clip"); s.add_argument("--frames", type=int, default=8)
    s.add_argument("--one-shot", action="store_true"); s.add_argument("--view", default="side", choices=sorted(cycle.SIGNALS))
    s.set_defaults(func=cmd_cycle)

    s = sub.add_parser("profile"); s.add_argument("anchor"); s.add_argument("out"); _key_args(s)
    s.add_argument("--despill", type=int, default=2); _float_arg(s, "--target-height", required=True)
    s.set_defaults(func=cmd_profile)

    s = sub.add_parser("register"); s.add_argument("clip"); s.add_argument("out"); s.add_argument("--profile", required=True)
    s.add_argument("--mode", default="foot", choices=["foot", "head"])
    s.add_argument("--step", type=int, default=1, help="snap shifts to multiples of this (the k-centroid factor)")
    s.set_defaults(func=cmd_register)

    s = sub.add_parser("finish"); s.add_argument("clip"); s.add_argument("out"); _key_args(s); _down_args(s)
    s.add_argument("--palette"); _float_arg(s, "--hold", default=0.02); s.set_defaults(func=cmd_finish)

    s = sub.add_parser("palette"); s.add_argument("out"); s.add_argument("clips", nargs="+")
    s.add_argument("--colors", type=int, default=32); _float_arg(s, "--merge", default=0.04)
    s.set_defaults(func=cmd_palette)

    s = sub.add_parser("atlas"); s.add_argument("out"); s.add_argument("name"); s.add_argument("clips", nargs="+")
    s.add_argument("--names"); _float_arg(s, "--fps", default=10); s.add_argument("--palette")
    s.set_defaults(func=cmd_atlas)

    s = sub.add_parser("qc"); s.add_argument("clip"); s.add_argument("--anchor"); _key_args(s)
    s.add_argument("--despill", type=int, default=2); s.add_argument("--one-shot", action="store_true")
    s.add_argument("--period", type=int); _float_arg(s, "--tau", default=0.08); s.set_defaults(func=cmd_qc)

    s = sub.add_parser("still"); s.add_argument("picture"); s.add_argument("out")
    s.add_argument("--key", required=True, choices=sorted(still.KEYS), help="the ground colour the picture was asked for on")
    s.add_argument("--min-ring", type=_share_arg, default=still.MIN_RING,
                   help="share of the outer ring that must be ground; lower it for a subject meant to reach the frame")
    s.add_argument("--strip-lean", action="store_true",
                   help="take every lean to the key out of the subject, for one that mirrors its ground")
    s.set_defaults(func=cmd_still)

    s = sub.add_parser("run"); s.add_argument("clip"); s.add_argument("out"); _key_args(s); _down_args(s)
    s.add_argument("--despill", type=int, default=2); s.add_argument("--frames", type=int, default=8)
    s.add_argument("--one-shot", action="store_true"); s.add_argument("--view", default="side", choices=sorted(cycle.SIGNALS))
    s.add_argument("--mode", choices=["foot", "head"], help="default: foot for side views, head for front and back")
    s.add_argument("--profile"); s.add_argument("--anchor"); _float_arg(s, "--target-height")
    s.add_argument("--palette"); _float_arg(s, "--hold", default=0.02)
    s.add_argument("--colors", type=int, default=32); _float_arg(s, "--merge", default=0.04)
    _float_arg(s, "--fps", default=10); _float_arg(s, "--tau", default=0.08)
    s.add_argument("--period", type=int, help="use this loop period instead of searching for one")
    s.add_argument("--margin", type=int, help="transparent px added left and right before registering")
    s.add_argument("--name"); s.set_defaults(func=cmd_run)
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        rep = a.func(a)
    except ClipError as e:
        print(f"cliptools {a.cmd}: {e}", file=sys.stderr)
        return 2
    print(json.dumps(rep, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
