#!/usr/bin/env python3
"""Checks of recut_dwa_sheets.py and of the six sheets it made.

Run:  2d/cliptools/.venv/bin/python 2d/prototypes/test_recut_dwa_sheets.py
It makes the sheets again in a folder that holds only the scripts and the renders. Exits non-zero if a check fails.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recut_dwa_sheets as recut  # noqa: E402

# Frame width and height, and the share of each that the subject spans. From the sheets the game shipped at 0.3.100, but for
# ice, rare-metals and unknown: those had a wide empty margin, and theirs is the box of the subject inside it, scaled up.
SHIPPED = {
    "hauler": (97, 256, 0.979, 0.992),
    "miner": (140, 256, 0.986, 0.992),
    "hub": (160, 160, 1.000, 1.000),
    "tank": (160, 160, 0.412, 1.000),
    "habitat": (160, 160, 0.375, 1.000),
    "solar": (160, 160, 0.713, 0.831),
    "dock": (160, 160, 0.675, 0.850),
    "iron": (249, 256, 0.988, 0.992),
    "ice": (256, 245, 1.000, 1.000),
    "silicates": (256, 243, 0.988, 0.992),
    "rare-metals": (256, 254, 1.000, 1.000),
    "unknown": (256, 245, 1.000, 1.000),
    "planet-0": (256, 256, 0.844, 0.840),
    "planet-1": (256, 256, 0.836, 0.836),
    "planet-2": (256, 256, 0.844, 0.840),
    "planet-3": (256, 256, 0.844, 0.840),
    "planet-4": (256, 256, 0.844, 0.840),
    "planet-5": (256, 256, 0.840, 0.809),
    "planet-6": (256, 256, 0.844, 0.840),
    "planet-7": (256, 256, 0.844, 0.840),
    "autominer": (256, 256, 0.992, 0.992),
    "leg_segment": (256, 88, 0.996, 0.989),
}
# Where the old cut had lost a part of the subject: what the whole subject spans.
WHOLE_AGAIN = {"planet-5": (0.844, 0.840), "hauler": (1.0, 1.0)}
WATCHED_RUN = """
import sys
opened = []
sys.addaudithook(lambda event, args: opened.append(str(args[0])) if event == "open" else None)
sys.path.insert(0, sys.argv[1])
import recut_dwa_sheets
recut_dwa_sheets.main(["--game", sys.argv[2]])
print("\\n".join(["OPENED"] + [p for p in opened if p.endswith((".png", ".webp", ".jpg"))]))
"""
FAILS = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {name} {'' if ok else detail}")
    if not ok:
        FAILS.append(name)


def digest(folder):
    """Hashes of the sheets, and of anything a stopped run left behind."""
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.name[0] == "." or "dwa_" in p.name}


def fails(call, text=""):
    try:
        call()
    except (SystemExit, OSError) as e:
        return text in str(e)
    return False


def span(alpha):
    ys, xs = np.flatnonzero((alpha > 127).any(1)), np.flatnonzero((alpha > 127).any(0))
    return (xs[-1] - xs[0] + 1) / alpha.shape[1], (ys[-1] - ys[0] + 1) / alpha.shape[0]


def check_sheets(folder):
    seen = []
    for sheet, (names, _) in recut.SHEETS.items():
        d = json.loads((folder / f"{sheet}.json").read_text())
        picture = Image.open(folder / d["meta"]["image"])
        check(f"S1 {sheet} has the game's frame names", list(d["frames"]) == list(names))
        check(f"S1 {sheet} is as large as it says", picture.size == tuple(d["meta"]["size"].values()), picture.size)
        alpha = np.asarray(picture)[..., 3]
        for name, f in d["frames"].items():
            x, y, w, h = f["frame"].values()
            seen.append(name)
            was = SHIPPED[name]
            inside = x >= 0 and y >= 0 and x + w <= picture.width and y + h <= picture.height
            shape = abs(w / h - was[0] / was[1]) <= 0.02 * was[0] / was[1] and max(w, h) == max(was[:2])
            check(f"S1 {name} has the shipped frame's size and shape", inside and shape, (x, y, w, h))
            if name in ("leg_segment", "autominer") or sheet == "dwa_station":
                check(f"S1 {name} is exactly the size the game's code counts on", (w, h) == was[:2], (w, h))
            got = span(alpha[y:y + h, x:x + w])
            want = WHOLE_AGAIN.get(name, was[2:])
            check(f"S1 {name} spans its frame as before", max(abs(got[0] - want[0]), abs(got[1] - want[1])) <= 0.02, got)
        r = d["license_record"]
        check(f"S6 {sheet} is cleared, and says how it was cut", r["status"] == "clean" and r["commercial_in_game"] is True
              and r["standalone_redistributable"] is True and "arithmetic with no model" in r["source"]["note"]
              and "corrected" not in r)
    check("S1 every shipped frame is there once", sorted(seen) == sorted(SHIPPED))


def main():
    check_sheets(recut.SAMPLES)
    listed = (HERE.parents[1] / "tools" / "validate_manifests.py").read_text()
    check("S6 the manifest gate reads all six", all(f"samples-2026-12-25-dwa-sheets/{s}.json" in listed for s in recut.SHEETS))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "2d"
        for part in ("cliptools/plain.py", "cliptools/still.py", "cliptools/clipio.py",
                     "prototypes/recut_dwa_sheets.py", "prototypes/build_atlas.py"):
            (root / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(HERE.parent / part, root / part)
        samples = root / "findings" / recut.SAMPLES.name
        shutil.copytree(recut.SAMPLES / "sources", samples / "sources")
        game = Path(tmp) / "game"
        run = subprocess.run([sys.executable, "-B", "-c", WATCHED_RUN, str(root / "prototypes"), str(game)],
                             capture_output=True, text=True, cwd=tmp)
        check("S2 a second run ends well", run.returncode == 0, run.stderr[-800:])
        if run.returncode == 0:
            check("S2 and gives the same sheets", digest(samples) == digest(recut.SAMPLES))
            opened = {Path(p) for p in run.stdout.split("OPENED\n")[1].split()}
            sources = {samples / "sources" / f"{n}.webp" for n in SHIPPED}
            own = {d / f".new-{s}.png" for d in (samples, game) for s in recut.SHEETS}
            check("S4 it reads the 22 renders and no other picture", sources <= opened and opened <= sources | own,
                  opened ^ (sources | own))
            for s in recut.SHEETS:
                plain, full = (json.loads((d / f"{s}.json").read_text()) for d in (game, samples))
                check(f"R3 the game's {s} is the same sheet with no record", list(plain) == ["frames", "meta"]
                      and all(plain[k] == full[k] for k in plain)
                      and (game / f"{s}.png").read_bytes() == (samples / f"{s}.png").read_bytes())

        before = digest(samples)
        shared = subprocess.run([sys.executable, "-B", str(root / "prototypes" / "recut_dwa_sheets.py"), "--game", str(samples)],
                                capture_output=True, text=True)
        check("R3 one folder for both kinds of sheet is refused", shared.returncode == 2 and before == digest(samples), shared.stderr)
        cuts = {n: Image.new("RGBA", (64, 64), (9, 9, 9, 255)) for n in SHIPPED}
        real, calls = recut.make_sheet, []

        def breaks_on_the_fourth(sheet, cuts):
            calls.append(sheet)
            if len(calls) == 4:
                raise OSError("no space left")
            return real(sheet, cuts)

        recut.make_sheet = breaks_on_the_fourth
        stopped = fails(lambda: recut.write_sheets(cuts, samples), "no space left")
        recut.make_sheet = real
        check("S5 a failure after the third sheet leaves the folder as it was", stopped and before == digest(samples))

        source = samples / "sources" / "ice.webp"
        a = np.asarray(Image.open(source).convert("RGB")).copy()
        a[500, 500, 0] ^= 1
        Image.fromarray(a).save(source, lossless=True)
        stopped = fails(lambda: recut.main(["--sources", str(source.parent), "--out", str(samples)]), "ice.webp is not the render")
        check("S5 one changed pixel in a render stops the run", stopped and before == digest(samples))
        (samples / "sources" / "sources.json").write_text("{}")
        check("S5 and so does a list of other frames", fails(lambda: recut.read_sources(source.parent), "lists other frames"))
    print("FAILED" if FAILS else "all ok")
    return bool(FAILS)


if __name__ == "__main__":
    sys.exit(main())
