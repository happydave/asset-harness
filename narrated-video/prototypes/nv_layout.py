#!/usr/bin/env python3
"""Layout: script + takes + alignments -> the manifest (every time absolute) and the capture sheet.

The narration is the clock. A narrated section lasts lead-in + take + tail, and its voice starts after
the lead-in. A silent section lasts its stated duration. A cued shot starts CUE_LEAD before its cue
word, so the dissolve into it (which begins at its start) is half done just after the word begins. A
section's first shot starts with the section, and every shot ends where the next begins: the shots
partition the video with no gap.

The manifest is the renderer's only input: nothing in it needs the script to read. The capture sheet
tells the owner what each capture shot needs, from the slot the narration leaves it.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
from pathlib import Path
from typing import Callable

import nv_captions as K
import nv_mix as NM
import nv_script as S

SIZE = (1920, 1080)
FPS = 30
CUE_LEAD = 0.15
MIN_SHOT = 1.5          # three 0.5 s crossfades: a shot shows alone for at least 1.0 s between its dissolves
CAPTURE_EXTS = (".mp4", ".mkv", ".mov")
EPS = 0.002


class LayoutError(ValueError):
    """The script's timing cannot be laid out. Raised before anything renders."""


def required_length(slot: float) -> int:
    """What the capture sheet asks the owner to record for a slot: a quarter more plus 2 s, whole seconds.
    The margin absorbs a later voice change moving the boundaries."""
    return math.ceil(slot * 1.25 + 2.0 - 1e-9)


def probe_duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                          "default=nk=1:nw=1", str(path)], capture_output=True, text=True)
    if out.returncode or not out.stdout.strip():
        raise LayoutError(f"cannot read capture {path}: {out.stderr.strip()[:200]}")
    return float(out.stdout.strip())


def _rel(path: Path, base: Path) -> str:
    return os.path.relpath(path, base)


def _find_capture(sh: S.Shot, script_dir: Path, run_dir: Path) -> Path | None:
    if sh.asset:
        p = (script_dir / sh.asset).resolve()
        if not p.is_file():
            raise LayoutError(f"shot {sh.id!r}: capture asset {p} does not exist")
        return p
    for ext in CAPTURE_EXTS:
        p = run_dir / "captures" / f"{sh.id}{ext}"
        if p.is_file():
            return p
    return None


def _section_shot_times(sec: S.Section, start: float, alignment: dict | None) -> list[tuple[float, dict]]:
    """Each shot's absolute start, plus what its cue rests on."""
    if sec.silent:
        given = [s.duration for s in sec.shots]
        durs = given if all(d is not None for d in given) else [sec.duration / len(sec.shots)] * len(sec.shots)
        out, t = [], start
        for d in durs:
            out.append((t, {}))
            t += d
        return out
    out = [(start, {})]
    written = alignment["written"]
    for sh in sec.shots[1:]:
        w = written[sec.text.cues[sh.id]]
        out.append((start + sec.lead_in + w["start"] - CUE_LEAD,
                    {"cue_word": w["text"], "cue_confidence": w["confidence"]}))
    return out


def layout(script: S.Script, records: dict[str, dict], alignments: dict[str, dict], run_dir: Path, *,
           final: bool = False, capture_duration: Callable[[Path], float] = probe_duration) -> dict:
    """Lay the script out into a manifest. `records`/`alignments` are keyed by section id (narrated only)."""
    script_dir = script.path.parent if script.path else Path.cwd()
    sections, shots, words, warnings = [], [], [], []
    t = 0.0
    for sec in script.sections:
        if sec.silent:
            length, voice, voice_start = sec.duration, None, None
        else:
            rec = records[sec.id]
            length = sec.lead_in + rec["duration"] + sec.tail
            voice, voice_start = rec["path"], round(t + sec.lead_in, 3)
            for w in alignments[sec.id]["written"]:
                words.append({"section": sec.id, "text": w["text"], "start": round(voice_start + w["start"], 3),
                              "end": round(voice_start + w["end"], 3), "confidence": w["confidence"]})
        end = t + length
        sections.append({"id": sec.id, "heading": sec.heading, "start": round(t, 3), "end": round(end, 3),
                         "voice": voice, "voice_start": voice_start})
        times = _section_shot_times(sec, t, None if sec.silent else alignments[sec.id])
        for i, (sh, (st, cue)) in enumerate(zip(sec.shots, times)):
            en = times[i + 1][0] if i + 1 < len(times) else end
            shots.append({"id": sh.id, "section": sec.id, "kind": sh.kind, "start": round(st, 3),
                          "end": round(en, 3), "captions": sh.captions, **cue, "_shot": sh,
                          **({"game_db": sh.game_db} if sh.kind == "capture" else {})})
            if cue.get("cue_confidence") == "low":
                msg = f"shot {sh.id!r} is cued on a low-confidence word {cue['cue_word']!r}"
                if final:
                    raise LayoutError(msg + " (refused in a final render)")
                warnings.append(msg)
        t = end
    for a, b in zip(shots, shots[1:]):
        b["start"] = a["end"]        # one rounding for both sides of every boundary
    for s in shots:
        if s["end"] - s["start"] < MIN_SHOT - EPS:
            raise LayoutError(f"shot {s['id']!r} is {s['end'] - s['start']:.2f}s, under the {MIN_SHOT}s minimum; "
                              f"move the next cue later or this one earlier")

    capture_rows = []
    for s in shots:
        sh: S.Shot = s.pop("_shot")
        slot = round(s["end"] - s["start"], 3)
        if sh.kind == "capture":
            path = _find_capture(sh, script_dir, run_dir)
            need = required_length(slot)
            row = {"id": sh.id, "section": sh.section, "record": sh.record, "slot": slot, "required": need,
                   "in_point": sh.in_point}
            if path is None:
                row["status"] = "missing"
                s.update(kind="slate", asset=f"cards/{sh.id}.png",
                         card={"slate": True, "id": sh.id, "record": sh.record, "required": need, "slot": slot})
            else:
                avail = capture_duration(path) - sh.in_point
                row["status"] = "ready" if avail >= slot - 1.0 / FPS else "too short"   # the renderer's rule
                row["available"] = round(avail, 3)
                s.update(asset=_rel(path, run_dir), in_point=sh.in_point, available=round(avail, 3))
            capture_rows.append(row)
        elif sh.kind == "card":
            s.update(asset=f"cards/{sh.id}.png", card={"title": sh.title, "subtitle": sh.subtitle})
        else:
            p = (script_dir / sh.asset).resolve()
            if not p.is_file():
                raise LayoutError(f"shot {sh.id!r}: asset {p} does not exist")
            s.update(asset=_rel(p, run_dir), kb=sh.kb)
    duration = round(t, 3)
    captions = K.build(words, shots, sections)
    beds = NM.build_cues(script.beds, sections, {sec.id: sec.bed for sec in script.sections})
    for c in captions:
        if c["low"]:
            warnings.append(f"caption at {c['start']:.2f}s rests on a low-confidence word: {' '.join(c['lines'])!r}")
    return {"name": script.name, "size": list(SIZE), "fps": FPS, "duration": duration, "final": final,
            "sections": sections, "shots": shots, "words": words, "captions": captions, "beds": beds,
            "mix": dict(script.mix), "warnings": warnings,
            "captures": capture_rows}


def capture_sheet(manifest: dict) -> str:
    """The owner's page: what to record for each capture shot, how long, and what is already there."""
    lines = [f"# Capture sheet — {manifest['name']}", "",
             "Record each clip in OBS and save it as `captures/<id>.mp4` (or `.mkv`, `.mov`) in this folder.",
             "A clip plays from its in-point for its slot; `required` adds a margin so a later voice change",
             "still fits.", "",
             "| id | section | record | slot (s) | required (s) | in-point (s) | status |",
             "|---|---|---|---|---|---|---|"]
    for r in manifest["captures"]:
        status = r["status"] + (f" ({r['available']:.1f} s after in-point)" if "available" in r else "")
        record = r["record"].replace("|", "\\|")
        lines.append(f"| {r['id']} | {r['section']} | {record} | {r['slot']:.1f} | {r['required']} | "
                     f"{r['in_point']:g} | {status} |")
    if not manifest["captures"]:
        lines.append("| — | — | no capture shots | — | — | — | — |")
    return "\n".join(lines) + "\n"


def write(manifest: dict, run_dir: Path) -> None:
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "capture-sheet.md").write_text(capture_sheet(manifest))
