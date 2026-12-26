#!/usr/bin/env python3
"""Make Deadweight Acquisitions' six sprite sheets from their original renders, cut out by arithmetic and no model.

Run with 2d/cliptools/.venv/bin/python:
    recut_dwa_sheets.py [--sources DIR] [--out DIR] [--game DIR]

It reads the renders in --sources and nothing else. --out gets each sheet with its licence record; --game gets the same
sheets with the plain JSON the game loads. Every sheet is written before the first old one is replaced.
"""
import argparse
import hashlib
import json
import os
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "cliptools")]

import build_atlas  # noqa: E402
from plain import cut_plain  # noqa: E402

SAMPLES = HERE.parent / "findings" / "samples-2026-12-25-dwa-sheets"
MAX_DIM = 256
SHEETS = {  # name -> (frames, how build_atlas packs them)
    "dwa_ships": (("hauler", "miner"), {}),
    "dwa_station": (("hub", "tank", "habitat", "solar", "dock"), {"cell": 160, "cols": 5}),
    "dwa_asteroids": (("iron", "ice", "silicates", "rare-metals", "unknown"), {}),
    "dwa_planet": (tuple(f"planet-{i}" for i in range(8)), {"cell": 256, "cols": 3}),
    "dwa_miner": (("autominer",), {}),
    "dwa_miner_leg": (("leg_segment",), {}),
}
# Kept in the render's whole frame, as every sheet with a cell is. The game scales a sprite by its frame, so trimming one of
# these would draw it larger.
WHOLE = {"ice", "rare-metals", "unknown"}
# Ground that the subject encloses, or that the frame's edge cuts off, by a point in each. Found by eye.
GAPS = {
    "miner": ((576, 380), (576, 400), (446, 590), (576, 640)),
    "hub": ((1022, 432), (0, 450)),
    "solar": ((577, 398), (445, 454), (445, 585), (576, 584), (423, 1016), (601, 1017)),
    "dock": ((512, 310), (424, 1013), (600, 1012)),
}
RECORD = {
    "status": "clean",
    "commercial_in_game": True,
    "standalone_redistributable": True,
    "source": {
        "kind": "local-generation",
        "note": "Z-Image Turbo and its Fun ControlNet (both Apache 2.0), no LoRAs or finetunes; "
                "the cut-out is arithmetic with no model (2d/cliptools/plain.py)",
    },
}
PROVENANCE = {"source_of_truth": "manual-import", "generator_script": "recut_dwa_sheets.py"}


def pixels_hash(rgb):
    return hashlib.sha256(rgb.tobytes()).hexdigest()


def read_sources(folder):
    """{frame: RGB pixels}. Refuses a render that is not the one listed."""
    listed = json.loads((folder / "sources.json").read_text())
    wanted = {name for names, _ in SHEETS.values() for name in names}
    if set(listed) != wanted:
        raise SystemExit(f"{folder}/sources.json lists other frames: {sorted(set(listed) ^ wanted)}")
    out = {}
    for name in listed:
        rgb = np.asarray(Image.open(folder / f"{name}.webp").convert("RGB"))
        if pixels_hash(rgb) != listed[name]["pixels_sha256"]:
            raise SystemExit(f"{name}.webp is not the render that sources.json lists")
        out[name] = rgb
    return out


def _cut(job):
    name, rgb = job
    return name, cut_plain(rgb, GAPS.get(name, ()))[0]


def cut_all(sources):
    with Pool(min(4, os.cpu_count() or 1)) as pool:
        return {name: Image.fromarray(rgba) for name, rgba in pool.imap_unordered(_cut, sources.items())}


def make_sheet(sheet, cuts):
    """(picture, descriptor) of one sheet."""
    names, layout = SHEETS[sheet]
    frames = []
    for name in names:
        size = layout.get("cell") or (MAX_DIM if name in WHOLE else 0)
        cut = cuts[name]
        frames.append((name, cut.resize((size, size), Image.LANCZOS) if size else build_atlas.fit(cut, MAX_DIM, 8)))
    return build_atlas.pack(sheet, frames, **layout)


def write_sheets(cuts, out, game=None):
    """Write all six sheets beside their targets first, then move them into place."""
    ready = []
    try:
        for sheet in SHEETS:
            picture, plain = make_sheet(sheet, cuts)
            record = {**plain, "schema_version": 3, "id": sheet.replace("_", "-"), "class": "sprite-atlas",
                      "license_record": RECORD, "provenance": PROVENANCE}
            for folder, descriptor in ((out, record), (game, plain)):
                if not folder:
                    continue
                folder.mkdir(parents=True, exist_ok=True)
                for end in (".png", ".json"):
                    ready.append((folder / f".new-{sheet}{end}", folder / f"{sheet}{end}"))
                picture.save(ready[-2][0])
                ready[-1][0].write_text(json.dumps(descriptor, indent=2))
        for made, target in ready:
            os.replace(made, target)
    finally:
        for made, _ in ready:
            made.unlink(missing_ok=True)
    return [target for _, target in ready]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", type=Path, default=SAMPLES / "sources")
    ap.add_argument("--out", type=Path, default=SAMPLES)
    ap.add_argument("--game", type=Path, help="the game's public/assets")
    args = ap.parse_args(argv)
    if args.game and args.game.resolve() == args.out.resolve():
        ap.error("--game and --out are one folder, and their JSON differs")
    for path in write_sheets(cut_all(read_sources(args.sources)), args.out, args.game):
        print(path)


if __name__ == "__main__":
    main()
