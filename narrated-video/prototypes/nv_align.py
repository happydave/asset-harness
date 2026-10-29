#!/usr/bin/env python3
"""Alignment: when each written word of a section is spoken, from its take and its known text.

Each paragraph of the take is aligned as one span against its spoken text by nv_align_worker.py in
music-video/.venv. The aligner returns one word per whitespace token. A word with no time takes a start
interpolated between its neighbours, and it and any word scored below LOW_SCORE are `low` confidence:
layout warns about a cue resting on one, and refuses it in a final render.

A written word's start is its first spoken token's start; it is `low` if any of its tokens is.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import nv_script as S
import nv_voices as V

HERE = Path(__file__).resolve().parent
WHISPERX_PY = HERE.parent.parent / "music-video" / ".venv" / "bin" / "python"
LOW_SCORE = 0.3


class AlignError(RuntimeError):
    """The aligner's output does not match the text it was given."""


def spans_for(sec: S.Section, record: dict) -> list[dict]:
    """One span per aligned paragraph: its spoken text, from its offset to the next one (or the take's end)."""
    texts = V.paragraphs_for(sec, record)
    offs = record["paragraph_offsets"]
    ends = offs[1:] + [record["duration"]]
    return [{"text": t, "start": o, "end": e} for t, o, e in zip(texts, offs, ends)]


def map_words(text: S.SectionText, spans: list[dict], raw: list[dict]) -> dict:
    """Turn the aligner's raw words into spoken-token and written-word timings. Pure."""
    tokens = text.spoken_tokens
    if len(raw) != len(tokens):
        raise AlignError(f"aligner returned {len(raw)} words for {len(tokens)} spoken tokens")
    span_of = [k for k, sp in enumerate(spans) for _ in sp["text"].split()]
    spoken = []
    for tok, w in zip(tokens, raw):
        timed = "start" in w and "end" in w
        low = not timed or w.get("score", 0.0) < LOW_SCORE
        spoken.append({"token": tok, "start": w.get("start"), "end": w.get("end"),
                       "score": w.get("score"), "confidence": "low" if low else "high"})
    # interpolate each run of untimed tokens between the timed starts (or span edges) around it
    j = 0
    while j < len(spoken):
        if spoken[j]["start"] is not None:
            j += 1
            continue
        k = j
        while k < len(spoken) and spoken[k]["start"] is None and span_of[k] == span_of[j]:
            k += 1
        sp = spans[span_of[j]]
        lo = spoken[j - 1]["start"] if j > 0 and span_of[j - 1] == span_of[j] else sp["start"]
        hi = spoken[k]["start"] if k < len(spoken) and span_of[k] == span_of[j] else sp["end"]
        for n, idx in enumerate(range(j, k), start=1):
            t = round(lo + (hi - lo) * n / (k - j + 1), 3)
            spoken[idx]["start"] = spoken[idx]["end"] = t
        j = k
    written = []
    for w in text.words:
        parts = [spoken[i] for i in w.spoken]
        written.append({"text": w.text, "start": parts[0]["start"], "end": parts[-1]["end"],
                        "confidence": "low" if any(p["confidence"] == "low" for p in parts) else "high"})
    return {"spoken": spoken, "written": written}


def align(sections: list[S.Section], records: dict[str, dict], run_dir: Path) -> dict[str, dict]:
    """Align every narrated section's take; write alignment/<id>.json and return them by section id."""
    if not WHISPERX_PY.exists():
        raise AlignError(f"alignment needs {WHISPERX_PY} (the music-video track's venv)")
    todo = [s for s in sections if not s.silent]
    jobs = [{"audio": str(run_dir / records[s.id]["path"]), "spans": spans_for(s, records[s.id])} for s in todo]
    with tempfile.TemporaryDirectory(dir=run_dir) as d:
        req = Path(d) / "align.json"
        req.write_text(json.dumps({"jobs": jobs}))
        res = subprocess.run([str(WHISPERX_PY), str(HERE / "nv_align_worker.py"), str(req)],
                             capture_output=True, text=True)
    if res.returncode:
        raise AlignError(f"nv_align_worker failed: {res.stderr.strip()[-600:]}")
    results = json.loads(res.stdout.strip().splitlines()[-1])["results"]
    out_dir = run_dir / "alignment"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = {}
    for sec, job, raw in zip(todo, jobs, results):
        try:
            mapped = map_words(sec.text, job["spans"], raw)
        except AlignError as e:
            raise AlignError(f"section {sec.id!r}: {e}") from e
        mapped["section"] = sec.id
        (out_dir / f"{sec.id}.json").write_text(json.dumps(mapped, indent=2) + "\n")
        out[sec.id] = mapped
    return out
