#!/usr/bin/env python3
"""The script: the `narrated-video` track's authored input.

A script is a JSON file: a voice, a lexicon, and ordered sections. A narrated section carries its
narration text; a silent one carries a duration. Each section owns its shots. A cue marker `[[shot-id]]`
before a word in the narration says that shot starts on that word; a section's first shot starts with
the section and carries no cue.

The lexicon maps a written form to a spoken one ("KI5" -> "K I five"). The spoken text goes to the voice
and to the aligner; the written words go to captions. `SectionText` keeps the map between them: the
aligner returns one entry per whitespace token of the spoken text, so written word i's timing comes from
the first of its spoken tokens.

Pure stdlib, no model code: it validates without a GPU or a venv.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from nv_mix import MIX_DEFAULTS

KINDS = ("capture", "still", "kenburns", "card")
BACKENDS = ("kokoro-local", "owner-recorded")
PLACEMENTS = ("bottom", "top", "off")
DEFAULT_GAME_DB = -14.0
DEFAULT_BED_DB = -20.0
INSTRUMENTAL = re.compile(r"\binstrumental\b", re.I)
DEFAULT_LEAD_IN = 0.5
DEFAULT_TAIL = 0.8
SILENT_SUM_TOL = 0.05

CUE_RE = re.compile(r"\[\[([A-Za-z0-9_-]+)\]\]")
PARA_RE = re.compile(r"\n\s*\n")
CORE_RE = re.compile(r"^(\W*)(.*?)(\W*)$", re.S)


class ScriptError(ValueError):
    """A script is malformed. Raised at load so nothing downstream runs on it."""


@dataclass
class Shot:
    id: str
    kind: str
    section: str
    asset: str = ""
    record: str = ""
    in_point: float = 0.0
    kb: dict = field(default_factory=lambda: {"zoom": "in", "pan": "c"})
    title: str = ""
    subtitle: str = ""
    duration: float | None = None
    captions: str = "bottom"
    game_db: float = DEFAULT_GAME_DB


@dataclass
class Word:
    text: str            # the written form, punctuation kept
    paragraph: int
    spoken: list[int]    # indices into the section's spoken tokens


@dataclass
class SectionText:
    paragraphs: list[str]            # spoken text, one string per paragraph
    words: list[Word]                # written words in order
    cues: dict[str, int]             # shot id -> index of the written word it starts on

    @property
    def spoken_tokens(self) -> list[str]:
        return [t for p in self.paragraphs for t in p.split()]


@dataclass
class Section:
    id: str
    heading: str
    shots: list[Shot]
    narration: str | None = None
    duration: float | None = None
    lead_in: float = DEFAULT_LEAD_IN
    tail: float = DEFAULT_TAIL
    text: SectionText | None = None
    bed: str | None = None

    @property
    def silent(self) -> bool:
        return self.narration is None


@dataclass
class Script:
    name: str
    voice: dict
    lexicon: dict[str, str]
    sections: list[Section]
    path: Path | None = None
    beds: dict[str, dict] = field(default_factory=dict)
    mix: dict = field(default_factory=lambda: dict(MIX_DEFAULTS))

    @property
    def shots(self) -> list[Shot]:
        return [sh for sec in self.sections for sh in sec.shots]


def speak(word: str, lexicon: dict[str, str]) -> list[str]:
    """The spoken tokens for one written word: its lexicon form when its core is a key, punctuation kept."""
    lead, core, trail = CORE_RE.match(word).groups()
    if core in lexicon:
        tokens = lexicon[core].split()
        tokens[0] = lead + tokens[0]
        tokens[-1] = tokens[-1] + trail
        return tokens
    return [word]


def parse_narration(section_id: str, narration: str, lexicon: dict[str, str]) -> SectionText:
    """Split narration into paragraphs and written words, resolve cues, and build the spoken text."""
    paragraphs: list[str] = []
    words: list[Word] = []
    cues: dict[str, int] = {}
    pending: list[str] = []
    n_spoken = 0
    for p_i, para in enumerate(p for p in PARA_RE.split(narration.strip()) if p.strip()):
        spoken_para: list[str] = []
        for token in para.split():
            pos = 0
            for m in CUE_RE.finditer(token):
                if m.start() != pos:
                    raise ScriptError(f"section {section_id!r}: cue {m.group(0)} must come before a word, "
                                      f"not inside {token!r}")
                pending.append(m.group(1))
                pos = m.end()
            rest = token[pos:]
            if not rest:
                continue
            if len(pending) > 1:
                raise ScriptError(f"section {section_id!r}: cues {pending} all start on word {rest!r}")
            for cue in pending:
                if cue in cues:
                    raise ScriptError(f"section {section_id!r}: shot {cue!r} is cued twice")
                cues[cue] = len(words)
            pending = []
            sp = speak(rest, lexicon)
            words.append(Word(text=rest, paragraph=len(paragraphs), spoken=list(range(n_spoken, n_spoken + len(sp)))))
            n_spoken += len(sp)
            spoken_para.extend(sp)
        if spoken_para:
            paragraphs.append(" ".join(spoken_para))
    if pending:
        raise ScriptError(f"section {section_id!r}: cue(s) {pending} not followed by a word")
    if not words:
        raise ScriptError(f"section {section_id!r}: narration has no words")
    return SectionText(paragraphs=paragraphs, words=words, cues=cues)


def _shot(d: dict, section_id: str, silent: bool) -> Shot:
    sid = d.get("id")
    if not isinstance(sid, str) or not sid:
        raise ScriptError(f"section {section_id!r}: a shot has no id")
    kind = d.get("kind")
    if kind not in KINDS:
        raise ScriptError(f"shot {sid!r}: unknown kind {kind!r} (one of {', '.join(KINDS)})")
    sh = Shot(id=sid, kind=kind, section=section_id, asset=d.get("asset", ""), record=d.get("record", ""),
              in_point=float(d.get("in_point", 0.0)), kb=d.get("kb", {"zoom": "in", "pan": "c"}),
              title=d.get("title", ""), subtitle=d.get("subtitle", ""),
              duration=float(d["duration"]) if "duration" in d else None,
              captions=d.get("captions", "bottom"), game_db=float(d.get("game_db", DEFAULT_GAME_DB)))
    if sh.captions not in PLACEMENTS:
        raise ScriptError(f"shot {sid!r}: captions must be one of {', '.join(PLACEMENTS)}, not {sh.captions!r}")
    if kind in ("still", "kenburns") and not sh.asset:
        raise ScriptError(f"shot {sid!r}: a {kind} shot needs an asset")
    if kind == "capture" and not sh.record.strip():
        raise ScriptError(f"shot {sid!r}: a capture shot needs `record`, what the owner should record")
    if kind == "card" and not sh.title.strip():
        raise ScriptError(f"shot {sid!r}: a card shot needs a title")
    if sh.duration is not None and not silent:
        raise ScriptError(f"shot {sid!r}: only a silent section's shots take a duration")
    if sh.in_point < 0:
        raise ScriptError(f"shot {sid!r}: in_point must be >= 0")
    return sh


def _section(d: dict, lexicon: dict[str, str]) -> Section:
    sec_id = d.get("id")
    if not isinstance(sec_id, str) or not sec_id:
        raise ScriptError("a section has no id")
    narration, duration = d.get("narration"), d.get("duration")
    if narration is not None and duration is not None:
        raise ScriptError(f"section {sec_id!r}: has both narration and a duration")
    if narration is None and duration is None:
        raise ScriptError(f"section {sec_id!r}: needs narration or, for a silent section, a duration")
    silent = narration is None
    shots = [_shot(s, sec_id, silent) for s in d.get("shots", [])]
    if not shots:
        raise ScriptError(f"section {sec_id!r}: has no shots")
    sec = Section(id=sec_id, heading=d.get("heading", ""), shots=shots, narration=narration,
                  duration=float(duration) if duration is not None else None,
                  lead_in=float(d.get("lead_in", DEFAULT_LEAD_IN)), tail=float(d.get("tail", DEFAULT_TAIL)),
                  bed=d.get("bed"))
    if silent:
        if sec.duration <= 0:
            raise ScriptError(f"section {sec_id!r}: duration must be positive")
        given = [s.duration for s in shots if s.duration is not None]
        if given and len(given) != len(shots):
            raise ScriptError(f"section {sec_id!r}: shot durations are given for some shots but not all")
        if given and abs(sum(given) - sec.duration) > SILENT_SUM_TOL:
            raise ScriptError(f"section {sec_id!r}: shot durations sum to {sum(given):.3f}s, "
                              f"not the section's {sec.duration:.3f}s")
        return sec
    sec.text = parse_narration(sec_id, narration, lexicon)
    own = [s.id for s in shots]
    for cue in sec.text.cues:
        if cue not in own:
            raise ScriptError(f"section {sec_id!r}: cue [[{cue}]] names no shot of this section")
    if own[0] in sec.text.cues:
        raise ScriptError(f"section {sec_id!r}: its first shot {own[0]!r} starts with the section "
                          f"and takes no cue")
    for s in own[1:]:
        if s not in sec.text.cues:
            raise ScriptError(f"section {sec_id!r}: shot {s!r} has no cue in the narration")
    order = [sec.text.cues[s] for s in own[1:]]
    if order != sorted(order):
        raise ScriptError(f"section {sec_id!r}: cues are out of shot order "
                          f"({', '.join(own[1:])} cued at words {order})")
    return sec


def _voice(d: dict) -> dict:
    backend = d.get("backend")
    if backend not in BACKENDS:
        raise ScriptError(f"voice: unknown backend {backend!r} (one of {', '.join(BACKENDS)})")
    v = {"backend": backend}
    if backend == "kokoro-local":
        if not d.get("voice"):
            raise ScriptError("voice: kokoro-local needs a voice name (e.g. af_heart)")
        v.update(voice=d["voice"], seed=int(d.get("seed", 0)), speed=float(d.get("speed", 1.0)))
    return v


def _beds(d: dict) -> dict[str, dict]:
    beds = {}
    for bid, b in (d or {}).items():
        tags = str(b.get("tags", ""))
        if not INSTRUMENTAL.search(tags):
            raise ScriptError(f"bed {bid!r}: tags must include `instrumental` (the bed is instrumental only)")
        beds[bid] = {"tags": tags, "bpm": int(b.get("bpm", 80)), "key": str(b.get("key", "C major")),
                     "seed": int(b.get("seed", 0)), "gain_db": float(b.get("gain_db", DEFAULT_BED_DB))}
    return beds


def from_dict(d: dict, path: Path | None = None) -> Script:
    lexicon = d.get("lexicon", {})
    if not isinstance(lexicon, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.split()
                                                for k, v in lexicon.items()):
        raise ScriptError("lexicon: must map written forms to non-empty spoken forms")
    sections = [_section(s, lexicon) for s in d.get("sections", [])]
    if not sections:
        raise ScriptError("script has no sections")
    seen: set[str] = set()
    for sec in sections:
        if sec.id in seen:
            raise ScriptError(f"duplicate section id {sec.id!r}")
        seen.add(sec.id)
    seen = set()
    for sh in (s for sec in sections for s in sec.shots):
        if sh.id in seen:
            raise ScriptError(f"duplicate shot id {sh.id!r}")
        seen.add(sh.id)
    beds = _beds(d.get("beds"))
    for sec in sections:
        if sec.bed is not None and sec.bed not in beds:
            raise ScriptError(f"section {sec.id!r}: bed {sec.bed!r} is not in the script's beds")
    unknown = set(d.get("mix", {})) - set(MIX_DEFAULTS)
    if unknown:
        raise ScriptError(f"mix: unknown setting(s) {sorted(unknown)}")
    mix = {**MIX_DEFAULTS, **{k: float(v) for k, v in d.get("mix", {}).items()}}
    return Script(name=d.get("name") or (path.stem.split(".")[0] if path else "untitled"),
                  voice=_voice(d.get("voice", {})), lexicon=lexicon, sections=sections, path=path,
                  beds=beds, mix=mix)


def load(path: Path) -> Script:
    path = Path(path)
    if not path.is_file():
        raise ScriptError(f"no script at {path}")
    try:
        d = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise ScriptError(f"{path} is not JSON: {e}") from e
    return from_dict(d, path.resolve())
