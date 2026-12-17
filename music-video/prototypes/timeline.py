#!/usr/bin/env python3
"""The lyric timeline: the `music-video` track's join between a song and its shots.

Everything downstream of the chosen song — which image belongs to which lyric, where the cuts fall,
the whole edit — is a function of *when each lyric line is sung*. This module defines the one format
that carries that, so the shot-list manifest cannot tell which route produced its timings:

  * owner-tap        (tap_align.py)      -- the floor; always works
  * demucs-whisperx  (align_posthoc.py)  -- post-hoc, model-independent
  * acestep-native   (WI 1003)           -- model-native, from ACE-Step's own cross-attention

Line-level is the target. Word-level is a bonus nothing here needs: there is no lip sync in scope,
and speech-trained aligners are documented to mis-read sung melisma as silence, so sub-line precision
on singing is not trustworthy anyway.

Pure stdlib, and deliberately free of any interactive or model code so it can be tested without a
human at a keyboard or a GPU in the loop.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

# A section tag: a line that is one pair of square brackets round text with a letter or digit in it. Nobody
# sings such a line, so a direction like [instrumental] or [slow, fading] is a tag too. Any other line is a lyric.
SECTION_RE = re.compile(r"^\s*\[([^\[\]]*[^\W_][^\[\]]*)\]\s*$")

# How confident we are in a line's timing.
#   owner -- a human tapped it; authoritative by definition
#   high  -- an automated route matched this line unambiguously
#   low   -- an automated route could not match it confidently; NEEDS REVIEW, never silently trusted
CONFIDENCES = ("owner", "high", "low")


@dataclass
class Line:
    index: int
    section: str
    text: str
    start: float
    end: float
    confidence: str = "owner"

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class Timeline:
    audio: str
    duration: float
    route: str
    lines: list[Line] = field(default_factory=list)
    notes: str = ""


class TimelineError(ValueError):
    """A timeline is malformed. Raised at emit time so a bad timeline never reaches disk."""


def sheet_sections(text: str) -> list[tuple[str | None, list[str]]]:
    """Split an authored lyric sheet into (label, lines), one for each tag that has lines.

    Two tags with one label stay two sections. Lines before the first tag come first, under None.
    Blank lines separate stanzas visually and carry no timing.
    """
    out: list[tuple[str | None, list[str]]] = [(None, [])]
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = SECTION_RE.match(line)
        if m:
            out.append((m.group(1).strip().lower(), []))
        else:
            out[-1][1].append(line)
    return [(label, lines) for label, lines in out if lines]


def parse_lyric_sheet(text: str) -> list[tuple[str, str]]:
    """An authored lyric sheet as (section, line) pairs.

    Structural tags ([verse], [chorus], ...) are the join key between a lyric line and a shot, and
    they survive even when precise timestamps do not — so they are carried through, not discarded.
    """
    return [("unknown" if label is None else label, line)
            for label, lines in sheet_sections(text) for line in lines]


def taps_to_timeline(entries: list[tuple[str, str]], taps: list[float], duration: float,
                     audio: str, route: str = "owner-tap", notes: str = "") -> Timeline:
    """Convert per-line tap times into spans.

    A tap marks a *boundary*, not a span: line i runs from its own tap to the next line's tap, and
    the last line runs to the end of the audio. That is the only sane reading of one keypress per
    line, and it is why a partially-tapped take is worthless — every line's end depends on the next
    line existing.
    """
    if len(taps) != len(entries):
        raise TimelineError(
            f"{len(taps)} taps for {len(entries)} lines — a partial take cannot be converted; re-run")
    lines = []
    for i, ((section, text), start) in enumerate(zip(entries, taps)):
        end = taps[i + 1] if i + 1 < len(taps) else duration
        lines.append(Line(index=i, section=section, text=text,
                          start=round(float(start), 3), end=round(float(end), 3),
                          confidence="owner"))
    tl = Timeline(audio=audio, duration=round(float(duration), 3), route=route, lines=lines, notes=notes)
    validate(tl)
    return tl


def validate(tl: Timeline) -> None:
    """Reject a malformed timeline rather than writing it.

    A downstream edit built on a silently-broken timeline is far more expensive to debug than a
    loud failure here.
    """
    if not tl.lines:
        raise TimelineError("timeline has no lines")
    if tl.duration <= 0:
        raise TimelineError(f"non-positive audio duration {tl.duration}")
    prev_start = -1.0
    for ln in tl.lines:
        if ln.confidence not in CONFIDENCES:
            raise TimelineError(f"line {ln.index}: unknown confidence {ln.confidence!r}")
        if not ln.text.strip():
            raise TimelineError(f"line {ln.index}: empty text")
        if ln.start < 0:
            raise TimelineError(f"line {ln.index}: negative start {ln.start}")
        if ln.end <= ln.start:
            raise TimelineError(f"line {ln.index}: end {ln.end} not after start {ln.start}")
        if ln.end > tl.duration + 1e-6:
            raise TimelineError(f"line {ln.index}: end {ln.end} beyond audio duration {tl.duration}")
        if ln.start < prev_start - 1e-6:
            raise TimelineError(f"line {ln.index}: start {ln.start} precedes previous line's start")
        prev_start = ln.start


def to_json(tl: Timeline) -> str:
    validate(tl)
    d = asdict(tl)
    return json.dumps(d, indent=2) + "\n"


def from_json(text: str) -> Timeline:
    d = json.loads(text)
    tl = Timeline(audio=d["audio"], duration=d["duration"], route=d["route"],
                  lines=[Line(**ln) for ln in d["lines"]], notes=d.get("notes", ""))
    validate(tl)
    return tl


def repeat_consistency(tl: Timeline) -> list[dict]:
    """Do the renditions of each repeated section agree on their inter-line intervals?

    A rendition is a run of consecutive lines with one section label; renditions whose line texts are
    identical (two or more lines) and whose labels agree before any " - " performance direction
    ("chorus" and "chorus - full choir") form a repeated section, reported under that base label.
    Each later rendition's intervals are compared with the first's. Renditions of the same words keep
    their phrasing (WI 1001: 0.04 s on a good chorus), so a large difference points at a mis-aligned
    line or a take that departs from its sheet. An interval touching a `low` line is unmeasured
    (None): an interpolated start is a placeholder.
    """
    runs: list[list[Line]] = []
    for ln in tl.lines:
        if runs and runs[-1][0].section == ln.section:
            runs[-1].append(ln)
        else:
            runs.append([ln])
    groups: dict[tuple, list[list[Line]]] = {}
    for run in runs:
        if len(run) >= 2:
            base = run[0].section.split(" - ")[0].strip()
            groups.setdefault((base, tuple(l.text for l in run)), []).append(run)

    def intervals(run: list[Line]) -> list[float | None]:
        return [None if "low" in (a.confidence, b.confidence) else b.start - a.start
                for a, b in zip(run, run[1:])]

    report = []
    for (section, _texts), rends in groups.items():
        if len(rends) < 2:
            continue
        first = intervals(rends[0])
        diffs = [[None if a is None or b is None else round(abs(b - a), 2) for a, b in zip(first, intervals(r))]
                 for r in rends[1:]]
        measured = [d for row in diffs for d in row if d is not None]
        report.append({
            "section": section,
            "renditions": [{"first_index": r[0].index, "start": r[0].start,
                            "intervals": [None if v is None else round(v, 2) for v in intervals(r)]} for r in rends],
            "differences": diffs,
            "max_difference": max(measured) if measured else None,
            "measured": len(measured),
            "comparable": sum(len(row) for row in diffs),
        })
    return report


def format_repeat_consistency(report: list[dict]) -> list[str]:
    """One printable line per repeated section, the same from every caller."""
    out = []
    for r in report:
        head = f"{r['section']} x{len(r['renditions'])}:"
        if r["max_difference"] is None:
            out.append(f"{head} unmeasured (low lines)")
        else:
            out.append(f"{head} max interval difference {r['max_difference']:.2f} s "
                       f"over {r['measured']}/{r['comparable']} intervals")
    return out


# A repeated section whose renditions differ by more than this, in any one inter-line interval, was
# not sung as the sheet repeats it. A starting value: good takes measured up to 1.06 s (Doon in the
# Deep), Clamor seed 702 sang the chorus where verse 2 should be and measured 4.91 s.
SHEET_DEPARTURE_S = 2.0


def sheet_departures(report: list[dict], limit: float = SHEET_DEPARTURE_S) -> list[str]:
    """Sections of a `repeat_consistency` report whose max difference exceeds `limit`.

    An unmeasured section is never a departure: there is nothing to read.
    """
    return [r["section"] for r in report if r["max_difference"] is not None and r["max_difference"] > limit]


# A section with fewer sung lines than this is never reported by `low_sections`: one missed line says
# little about the take.
LOW_SECTION_MIN_SUNG = 2


def _is_sung(label: str, text: str) -> bool:
    """False for a line wholly in parentheses (an ad-lib) and for a line marked whispered: a good take can
    leave an ad-lib unrecognised, and usually leaves a whispered line so."""
    if "whisper" in label or re.match(r"\(\s*whisper", text, re.IGNORECASE):
        return False
    removed = 1
    while removed:  # innermost parentheses first
        text, removed = re.subn(r"\([^()]*\)", "", text)
    return re.search(r"\w", text) is not None


def low_sections(tl: Timeline, sheet: str) -> list[str]:
    """Names of the tagged sections of `sheet` with every line `low`, at least LOW_SECTION_MIN_SUNG of them sung.

    The sections come from the sheet, because two blocks with one label in a row are a single run of
    lines in the timeline. A label whose base (before any " - " direction) belongs to several sections
    is named with its place: "verse (2 of 2)". Raises TimelineError when `tl` was not made from `sheet`.
    """
    sections = sheet_sections(sheet)
    if [line for _, lines in sections for line in lines] != [ln.text for ln in tl.lines]:
        raise TimelineError("the timeline's lines are not the sheet's lines")
    bases = [label.split(" - ")[0].strip() if label is not None else None for label, _ in sections]
    out, at = [], 0
    for i, (label, lines) in enumerate(sections):
        timed = tl.lines[at:at + len(lines)]
        at += len(lines)
        if label is None or any(ln.confidence != "low" for ln in timed):
            continue
        if sum(_is_sung(label, line) for line in lines) < LOW_SECTION_MIN_SUNG:
            continue
        total = bases.count(bases[i])
        out.append(label if total == 1 else f"{label} ({bases[:i + 1].count(bases[i])} of {total})")
    return out


def _lrc_stamp(t: float) -> str:
    m, s = divmod(max(0.0, t), 60)
    return f"[{int(m):02d}:{s:05.2f}]"


def to_lrc(tl: Timeline) -> str:
    """Standard LRC — the interchange format any media player can check by ear.

    Emitted alongside the JSON precisely so a timeline is verifiable without writing a tool: load the
    audio and the .lrc in a player and watch whether the words land.
    """
    validate(tl)
    head = [f"[re:asset-harness music-video ({tl.route})]", f"[length:{_lrc_stamp(tl.duration)[1:-1]}]"]
    body = [f"{_lrc_stamp(ln.start)}{ln.text}" for ln in tl.lines]
    return "\n".join(head + body) + "\n"


def write(tl: Timeline, stem: Path) -> tuple[Path, Path]:
    """Write both representations. JSON is what the shot list consumes; LRC is what a human checks."""
    stem.parent.mkdir(parents=True, exist_ok=True)
    j, l = stem.with_suffix(".timeline.json"), stem.with_suffix(".lrc")
    j.write_text(to_json(tl))
    l.write_text(to_lrc(tl))
    return j, l
