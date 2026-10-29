#!/usr/bin/env python3
"""Run a narrated-video script end to end: takes, alignment, layout, cards, render.

    python3 narrate.py inputs/sample.script.json --out outputs/sample
    python3 narrate.py <script> --out <dir> --final      # refuses slates, short captures, low-confidence cues

Writes under <dir>: narration/ (takes and recipes), alignment/, manifest.json, capture-sheet.md, cards/,
work/, <name>.srt and <name>.mp4 (captions burned in). Every stage runs every time; resuming and caching
are not here yet.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import nv_align as A
import nv_captions as K
import nv_cards as C
import nv_layout as L
import nv_render as R
import nv_script as S
import nv_voices as V

ERRORS = (S.ScriptError, V.VoiceError, A.AlignError, L.LayoutError, C.CardError, R.RenderError, R.MV.RenderError)


def run(script_path: Path, out: Path, *, final: bool = False) -> Path:
    t0 = time.time()
    sc = S.load(script_path)
    out.mkdir(parents=True, exist_ok=True)
    print(f"script   {sc.name}: {len(sc.sections)} sections, {len(sc.shots)} shots, voice {sc.voice['backend']}")
    records = {}
    for sec in sc.sections:
        if sec.silent:
            continue
        t = time.time()
        records[sec.id] = V.take(sec, sc.voice, out)
        print(f"take     {sec.id}: {records[sec.id]['duration']:.2f}s ({time.time() - t:.1f}s)")
    t = time.time()
    alignments = A.align(sc.sections, records, out)
    lows = sum(w["confidence"] == "low" for a in alignments.values() for w in a["written"])
    print(f"align    {sum(len(a['written']) for a in alignments.values())} words, {lows} low ({time.time() - t:.1f}s)")
    m = L.layout(sc, records, alignments, out, final=final)
    L.write(m, out)
    for w in m["warnings"]:
        print(f"   warning: {w}")
    slates = sum(s["kind"] == "slate" for s in m["shots"])
    print(f"layout   {m['duration']:.2f}s, {len(m['shots'])} shots, {slates} slate(s) -> manifest.json, capture-sheet.md")
    C.render_cards(m, out)
    srt = K.write_srt(m["captions"], out / f"{sc.name}.srt")
    print(f"captions {len(m['captions'])} cues -> {srt.name}")
    t = time.time()
    video = R.render(m, out, out / f"{sc.name}.mp4")
    print(f"render   {video} ({time.time() - t:.1f}s; {time.time() - t0:.1f}s in all)")
    return video


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("script")
    ap.add_argument("--out", required=True)
    ap.add_argument("--final", action="store_true")
    args = ap.parse_args()
    try:
        run(Path(args.script), Path(args.out), final=args.final)
    except ERRORS as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
