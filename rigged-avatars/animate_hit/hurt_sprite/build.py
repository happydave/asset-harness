#!/usr/bin/env python3
"""Picked frames of a clip to a held-frame sprite, through cliptools `run` as it is.

  build.py WORK OUT NAME...        NAMEs are entries of picks.json

WORK is animate_hit/work on `ai` (the clips); each sprite goes to OUT/<name>/ (cliptools' output), with the hold times
written into its atlas JSON, and OUT/<name>.gif loops it on grey at three times its size.

`run --one-shot --frames N` drops a clip's last frame, so cliptools is given the N picks and the last one twice.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
CLIPTOOLS = HERE.parents[2] / "2d/cliptools/cliptools.py"
GREY = (96, 100, 108)


def on_grey(path, zoom):
    im = Image.open(path).convert("RGBA")
    c = Image.new("RGBA", im.size, GREY + (255,))
    c.alpha_composite(im)
    return c.convert("RGB").resize((im.width * zoom, im.height * zoom), Image.NEAREST)


def build(work, out, name, spec):
    n = len(spec["frames"])
    if len(spec["ms"]) != n:
        raise SystemExit(f"{name}: {n} frames, {len(spec['ms'])} hold times")
    src = out / "picked" / name
    src.mkdir(parents=True)
    for i, f in enumerate([*spec["frames"], spec["frames"][-1]]):
        shutil.copyfile(work / spec["clip"] / spec["file"].format(f + spec["first"]), src / f"{i:02d}_src{f:02d}.png")
    cmd = [sys.executable, str(CLIPTOOLS), "run", str(src), str(out / name), "--anchor", str(work / spec["anchor"]),
           "--target-height", "512", "--kcentroid", "4", "--erode", "0", "--one-shot", "--frames", str(n),
           "--view", "side", "--merge", str(spec.get("merge", 0.04)), "--name", name]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"{name}: {r.stdout[-800:]}{r.stderr[-800:]}")
    rep = json.loads((out / name / "report.json").read_text())
    if rep["cycle"]["picks"] != list(range(n)):
        raise SystemExit(f"{name}: cliptools picked {rep['cycle']['picks']}")
    atlas = out / name / f"{name}.json"
    d = json.loads(atlas.read_text())
    for i, ms in enumerate(spec["ms"]):
        d["frames"][f"{name}_{i}"]["duration"] = ms
    atlas.write_text(json.dumps(d, indent=1))
    ims = [on_grey(p, 3) for p in sorted((out / name / "frames").glob("*.png"))]
    ims[0].save(out / f"{name}.gif", save_all=True, append_images=ims[1:], duration=spec["ms"], loop=0, disposal=1)
    q = rep["qc"]
    print(name, "frames", spec["frames"], "cell", Image.open(next((out / name / "frames").glob("*.png"))).size,
          "shifts", [s["shift"] for s in rep["register"]], "scale", round(rep["profile"]["scale"], 4),
          "absent", q["absent_colours"].get("value"))


def main():
    work, out = Path(sys.argv[1]), Path(sys.argv[2])
    picks = json.loads((HERE / "picks.json").read_text())
    for name in sys.argv[3:]:
        build(work, out, name, picks[name])


if __name__ == "__main__":
    main()
