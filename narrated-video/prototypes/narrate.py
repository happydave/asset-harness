#!/usr/bin/env python3
"""Run a narrated-video script end to end, resuming from what an earlier run already made.

    python3 narrate.py inputs/sample.script.json --out outputs/sample
    python3 narrate.py <script> --out <dir> --final      # refuses slates, short captures, low-confidence cues
    python3 narrate.py <script> --out <dir> --force      # ignore every cache

Writes under <dir>: run.json (where the run stands), narration/ (takes and recipes), alignment/,
manifest.json, capture-sheet.md, cards/, work/ (cache), <name>.srt and <name>.mp4 (captions burned in;
a draft carries a DRAFT mark). Re-running reuses every take, alignment, segment and section whose inputs
are unchanged; see nv_driver.py.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import nv_driver as D

ERRORS = D.ERRORS


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("script")
    ap.add_argument("--out", required=True)
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    try:
        D.run(Path(args.script), Path(args.out), final=args.final, force=args.force)
    except ERRORS as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
