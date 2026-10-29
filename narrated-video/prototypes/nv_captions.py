#!/usr/bin/env python3
"""Captions: the aligned written words become cues, an SRT sidecar, and an ASS script to burn in.

Cues are cut from each section's words in order: at most two lines of 42 characters, at most 6 s, a new
cue after each sentence, and, when a long sentence must split, after a comma or semicolon in the second
half of the cue if there is one. A cue never crosses a section, and is split where the shot under it
changes caption placement. Times come from the alignment only: a cue starts on its first word and ends
0.3 s after its last, never past the next cue or its section's end.

The SRT keeps every cue; the ASS leaves out cues placed `off`, so the picture honours placement while the
sidecar stays the whole text. Pure stdlib.
"""
from __future__ import annotations

import re
from pathlib import Path

MAX_CHARS = 42
MAX_LINES = 2
MAX_SPAN = 6.0
HOLD = 0.3
MIN_SHOW = 0.8
SENTENCE_END = re.compile(r"[.?!][\"'”’)\]]*$")
CLAUSE_END = re.compile(r"[,;:—–][\"'”’)\]]*$")
WORD_JOINER = "⁠"


def wrap(words: list[str]) -> list[str]:
    """Greedy lines of at most MAX_CHARS; a word longer than that stands alone."""
    lines: list[str] = []
    for w in words:
        if lines and len(lines[-1]) + 1 + len(w) <= MAX_CHARS:
            lines[-1] += " " + w
        else:
            lines.append(w)
    return lines


def _fits(cue: list[dict]) -> bool:
    return (len(wrap([w["text"] for w in cue])) <= MAX_LINES
            and cue[-1]["end"] - cue[0]["start"] <= MAX_SPAN)


def placement_at(shots: list[dict], t: float) -> str:
    for s in shots:
        if s["start"] <= t < s["end"]:
            return s.get("captions", "bottom")
    return shots[-1].get("captions", "bottom") if shots else "bottom"


def _group(words: list[dict], shots: list[dict]) -> list[list[dict]]:
    """One section's words -> word groups, one per cue."""
    groups: list[list[dict]] = []
    cue: list[dict] = []
    place = None

    def close(upto: int | None = None) -> list[dict]:
        nonlocal cue
        keep, rest = (cue, []) if upto is None else (cue[:upto], cue[upto:])
        if keep:
            groups.append(keep)
        cue = rest
        return rest

    for w in words:
        p = placement_at(shots, w["start"])
        if cue and p != place:
            close()
        if cue and not _fits(cue + [w]):
            half = (len(cue) + 1) // 2
            split = next((k + 1 for k in range(len(cue) - 1, half - 1, -1) if CLAUSE_END.search(cue[k]["text"])),
                         None)
            close(split)
            if cue and not _fits(cue + [w]):
                close()
        cue.append(w)
        place = p
        if SENTENCE_END.search(w["text"]):
            close()
    close()
    return groups


def build(words: list[dict], shots: list[dict], sections: list[dict]) -> list[dict]:
    """Every narrated section's words (absolute times, written forms) -> timed cues."""
    groups: list[tuple[dict, list[dict]]] = []
    for sec in sections:
        own = [w for w in words if w["section"] == sec["id"]]
        groups += [(sec, g) for g in _group(own, shots)]
    cues = []
    for i, (sec, g) in enumerate(groups):
        start = g[0]["start"]
        bounds = [sec["end"]] + ([groups[i + 1][1][0]["start"]] if i + 1 < len(groups) else [])
        end = min([g[-1]["end"] + HOLD] + bounds)
        if end - start < MIN_SHOW:
            end = min([start + MIN_SHOW] + bounds)
        cues.append({"section": sec["id"], "start": round(start, 3), "end": round(end, 3),
                     "lines": wrap([w["text"] for w in g]), "placement": placement_at(shots, start),
                     "low": any(w["confidence"] == "low" for w in g)})
    return cues


def _srt_time(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def srt(cues: list[dict]) -> str:
    blocks = [f"{i}\n{_srt_time(c['start'])} --> {_srt_time(c['end'])}\n" + "\n".join(c["lines"])
              for i, c in enumerate(cues, start=1)]
    return "\n\n".join(blocks) + "\n" if blocks else ""


def _ass_time(t: float) -> str:
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def ass_escape(text: str) -> str:
    """Make caption text draw literally under libass: braces open overrides and a backslash can start
    \\N, \\n or \\h, so a backslash is followed by an invisible word joiner and braces are escaped."""
    return text.replace("\\", "\\" + WORD_JOINER).replace("{", "\\{").replace("}", "\\}")


ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, \
Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, \
MarginV, Encoding
Style: Bottom,DejaVu Sans,52,&H00FFFFFF,&H00FFFFFF,&H30101010,&H00000000,0,0,0,0,100,100,0,0,3,10,0,2,160,160,56,1
Style: Top,DejaVu Sans,52,&H00FFFFFF,&H00FFFFFF,&H30101010,&H00000000,0,0,0,0,100,100,0,0,3,10,0,8,160,160,56,1
Style: Mark,DejaVu Sans,30,&H00FFFFFF,&H00FFFFFF,&H40101010,&H00000000,1,0,0,0,100,100,2,0,3,8,0,7,40,40,32,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ass(cues: list[dict], draft_mark_until: float | None = None) -> str:
    """The ASS script for burning: `off` cues are left out. With `draft_mark_until`, a DRAFT label sits in
    the top-left corner from 0 to that time."""
    rows = []
    if draft_mark_until is not None:
        rows.append(f"Dialogue: 1,{_ass_time(0.0)},{_ass_time(draft_mark_until)},Mark,,0,0,0,,DRAFT")
    for c in cues:
        if c["placement"] == "off":
            continue
        style = "Top" if c["placement"] == "top" else "Bottom"
        text = "\\N".join(ass_escape(ln) for ln in c["lines"])
        rows.append(f"Dialogue: 0,{_ass_time(c['start'])},{_ass_time(c['end'])},{style},,0,0,0,,{text}")
    return ASS_HEADER + "\n".join(rows) + ("\n" if rows else "")


def drawable(cues: list[dict]) -> bool:
    return any(c["placement"] != "off" for c in cues)


def write_srt(cues: list[dict], path: Path) -> Path:
    path.write_text(srt(cues))
    return path
