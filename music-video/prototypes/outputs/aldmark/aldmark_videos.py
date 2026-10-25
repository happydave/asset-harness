#!/usr/bin/env python3
"""Aldmark music videos: run_brief.py over a brief in briefs/, reusing the accepted song takes.

The song stage reuses any take already in <out>/song, so the accepted takes are copied there first
and the brief's song_seeds name them. The aligner hard-codes English; a brief whose song carries a
`language` other than en is aligned through align_lang.py with a multilingual model.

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


class LangTools(RB.Tools):
    def __init__(self, language: str, **kw):
        super().__init__(**kw)
        self.language = language

    def align(self, audio, sheet, out_stem):
        if self.language == "en":
            return super().align(audio, sheet, out_stem)
        venv_py = RB.TRACK / ".venv" / "bin" / "python"
        r = subprocess.run([str(venv_py), str(HERE / "align_lang.py"), "--lang", self.language,
                            "--audio", str(audio), "--lyrics", str(sheet), "--out", str(out_stem),
                            "--model", "small"], capture_output=True, text=True)
        if r.returncode != 0:
            raise RB.Stop(f"alignment failed:\n{r.stdout[-800:]}\n{r.stderr[-800:]}")
        print("\n".join(r.stdout.strip().splitlines()[-6:]))
        return out_stem.with_suffix(".timeline.json")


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
    tools = LangTools(brief["song"].get("language", "en"))
    try:
        return RB.run(brief_path, out, mode=args.mode, tools=tools,
                      accept_brief_change=args.accept_brief_change)
    except RB.Stop as e:
        print(str(e), file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
