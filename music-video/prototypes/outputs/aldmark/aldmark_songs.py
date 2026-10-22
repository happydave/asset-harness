#!/usr/bin/env python3
"""Aldmark song sweep: songs from the tickets song book through the song stage (select_song.py).

The song book (tickets docs/projects/aldmark/songs.md) is the single source of the tags, settings and
lyrics. generate_song.build_graph sends `language: en` to the encoder; this script wraps it to send
each spec's `language` instead, so German songs are sung as German.

    python3 aldmark_songs.py "Namen im Stein" "Die Feuerkette" "Doon in the Deep" [--seeds 4611,4612,4613]
"""
import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import generate_song as gs  # noqa: E402
import select_song  # noqa: E402

SONG_BOOK = Path("/home/notdave/Documents/tickets/docs/projects/aldmark/songs.md")


def slug(title: str) -> str:
    t = title.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    return "aldmark_" + re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def parse_song(book: str, title: str) -> dict:
    m = re.search(rf"^#### (?:\d+\. )?{re.escape(title)}\b.*?$(.*?)(?=^#### |\Z)", book, re.M | re.S)
    if not m:
        raise SystemExit(f"song {title!r} not in {SONG_BOOK}")
    body = m.group(1)
    tags = re.search(r"^- \*\*tags:\*\* (.+)$", body, re.M).group(1).strip()
    nums = re.search(r"\*\*bpm\*\* (\d+) · \*\*key\*\* ([^·]+?) · \*\*seconds\*\* (\d+) · \*\*language\*\* (\w+)", body)
    lyrics = re.search(r"^```\n(.*?)^```", body, re.M | re.S).group(1)
    return {"name": slug(title), "seconds": float(nums.group(3)), "bpm": int(nums.group(1)),
            "key": nums.group(2).strip(), "tags": tags, "lyrics": lyrics, "language": nums.group(4)}


def with_language(build_graph):
    def wrapped(spec, seed, prefix, **kw):
        graph = build_graph(spec, seed, prefix, **kw)
        graph["5"]["inputs"]["language"] = spec.get("language", "en")
        return graph
    return wrapped


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("titles", nargs="+")
    ap.add_argument("--seeds", default="4611,4612,4613")
    args = ap.parse_args()
    gs.build_graph = with_language(gs.build_graph)
    book = SONG_BOOK.read_text()
    worst = 0
    for title in args.titles:
        spec = parse_song(book, title)
        spec_path = HERE / f"{spec['name']}.song.json"
        import json
        spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=1) + "\n")
        print(f"== {title} -> {spec_path.name} ({spec['language']}, {spec['seconds']:.0f}s)", flush=True)
        rc = select_song.main(["--spec", str(spec_path), "--seeds", args.seeds,
                               "--out", str(HERE / spec["name"])])
        worst = max(worst, rc or 0)
    return worst


if __name__ == "__main__":
    sys.exit(main())
