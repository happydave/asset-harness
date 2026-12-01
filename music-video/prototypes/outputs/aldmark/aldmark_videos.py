#!/usr/bin/env python3
"""Aldmark music videos: run_brief.py over a brief in briefs/, reusing the accepted song takes.

The song stage reuses any take already in <out>/song, so the accepted takes are copied there first
and the brief's song_seeds name them. The song spec's `language` (de for the German songs) reaches the
encoder and the aligner through run_brief.py itself, which picks a multilingual model for a non-English song.

    python3 aldmark_videos.py aldmark_die_feuerkette [--mode provisional]
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROTO = HERE.parents[1]
sys.path.insert(0, str(PROTO))
import run_brief as RB  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("song")
    ap.add_argument("--mode", default="provisional", choices=["assisted", "provisional"])
    ap.add_argument("--wi", default="2472", help="the work item whose live reeve claim on ai2 the run needs")
    ap.add_argument("--accept-brief-change", action="store_true",
                    help="re-derive after a brief edit; shots whose prompt changed are re-swept")
    args = ap.parse_args()
    # Stills and songs queue GPU jobs on ai2: refuse to start without this work item's live claim there.
    if subprocess.run(["reeve", "claims", "ai2", "--wi", args.wi], capture_output=True).returncode != 0:
        print(f"refused: no live reeve claim on ai2 for WI {args.wi}", file=sys.stderr)
        return 4
    brief_path = HERE / "briefs" / f"{args.song}.brief.json"
    brief = json.loads(brief_path.read_text())
    out = HERE / "videos" / args.song
    song_dir = out / "song"
    song_dir.mkdir(parents=True, exist_ok=True)
    for seed in brief["candidates"]["song_seeds"]:
        src = HERE / args.song / f"{args.song}_seed{seed}.flac"
        dst = song_dir / src.name
        if not dst.exists():
            shutil.copy2(src, dst)
    try:
        return RB.run(brief_path, out, mode=args.mode,
                      accept_brief_change=args.accept_brief_change)
    except RB.Stop as e:
        print(str(e), file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
