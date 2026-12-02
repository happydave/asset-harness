#!/usr/bin/env python3
"""Post-hoc lyric alignment: Demucs vocal stem -> WhisperX -> reconcile against the KNOWN lyrics.

The model-independent route. It works on any song — including one brought from outside this
pipeline — and it keeps working when ACE-Step is replaced, which is why it exists alongside the
model-native route (WI 1003).

Three steps, and the third is the one that matters:

  1. SEPARATE. Demucs (htdemucs) pulls the vocal stem out of the mix. This is not an optimisation:
     Whisper's lyric-transcription WER on a full mix vs a separated stem is 47.2% -> 27.7%
     (arXiv 2506.15514). Aligning against the mix is not a shortcut worth taking.

  2. RECOGNISE. WhisperX transcribes the stem and force-aligns it to word-level timings with a
     wav2vec2 model. Diarization is deliberately NOT used: the material is single-vocalist, and
     enabling it drags in pyannote (CC-BY-4.0 + HF-gated models) for no benefit.

  3. RECONCILE. We already know what was sung — the authored lyric sheet is an input, not something
     to rediscover. So the recognised word stream is sequence-matched against the known token
     stream, and each known LINE takes its timing from the recognised words that matched it. A line
     whose match is too thin is marked `low` confidence and interpolated, never silently guessed.

Known failure mode, expected and not tuned away: speech-trained aligners systematically mis-read
sung MELISMA (sustained/ornamented runs) as silence, because their acoustic models carry speech
phone-duration statistics and model no pitch. Line-level is therefore the honest granularity; word
timings inside a long held note are not to be trusted.

Runs on CPU by default — 75 seconds of audio does not need a GPU, and CPU-only torch sidesteps the
CUDA-version question entirely. Pass `--device cuda` if there is a reason to.

Environment: this script needs the track-local venv (`music-video/.venv`), NOT the system python.
    music-video/.venv/bin/python prototypes/align_posthoc.py ...
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import timeline as tlmod

# Runs of letters, digits and apostrophes in any script; underscore separates. On ASCII this is
# exactly `[a-z0-9']+` after lowercasing, so English tokenises as it always has.
WORD_RE = re.compile(r"(?:[^\W_]|')+")

# Fraction of a line's tokens that must match for `high` confidence.
MIN_MATCH = 0.34

# Demucs's default applies one random 0-0.5 s time offset per run, so the stem, and the words recognised
# on it, change from run to run. 0 makes separation repeatable.
DEMUCS_SHIFTS = 0

ENGLISH_MODEL = "small.en"
MULTILINGUAL_MODEL = "small"


def resolve_model(language: str, model: str | None) -> str:
    """The faster-whisper model for a song: `small.en` for English, `small` for any other language.

    An explicit model is used as given, except an English-only one (`*.en`) for a non-English song,
    which would transcribe the words as English.
    """
    if model is None:
        return ENGLISH_MODEL if language == "en" else MULTILINGUAL_MODEL
    if model.endswith(".en") and language != "en":
        raise ValueError(f"model {model} is English-only; it cannot transcribe a song in {language!r}")
    return model


def run_notes(route_note: str, model: str, language: str, n_words: int, n_high: int, n_lines: int,
              min_match: float, t_sep: float, t_asr: float) -> str:
    """The timeline's `notes`. An English run names no language, so its notes match earlier runs'."""
    lang = "" if language == "en" else f"; language={language}"
    return (f"{route_note}; whisper={model}{lang}; {n_words} words recognised; "
            f"{n_high}/{n_lines} lines matched >= {min_match:.0%} of tokens; "
            f"separation {t_sep:.0f}s, asr+align {t_asr:.0f}s")


def normalize(text: str) -> list[str]:
    """Case-folded word tokens. Both streams get the same treatment so they are comparable.

    NFC first, so a decomposed `ü` is one letter; case-folding maps `ß` to `ss`, which also matches
    an ASR that spells it that way.
    """
    return WORD_RE.findall(unicodedata.normalize("NFC", text).casefold().replace("’", "'"))


def word_token(word: str) -> str | None:
    """The token a recognised word contributes: its first, or None for a word with none."""
    tok = normalize(word)
    return tok[0] if tok else None


def separate_vocals(audio: Path, work: Path, device: str) -> Path:
    """Demucs htdemucs -> vocals stem. Returns the stem path."""
    work.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "demucs", "--two-stems", "vocals", "--shifts", str(DEMUCS_SHIFTS),
           "-n", "htdemucs", "-d", device, "-o", str(work), str(audio)]
    print(f"  demucs: {' '.join(cmd[-6:])}")
    subprocess.run(cmd, check=True)
    stem = work / "htdemucs" / audio.stem / "vocals.wav"
    if not stem.exists():
        raise SystemExit(f"demucs produced no vocals stem at {stem}")
    return stem


def recognise(stem: Path, device: str, model_name: str, compute_type: str,
              language: str = "en") -> list[dict]:
    """WhisperX transcribe + word-level align on the stem. Returns the timed words as WhisperX gave
    them: `{"word", "start", "end"}`, raw text, a word with no token included."""
    import whisperx

    audio = whisperx.load_audio(str(stem))
    model = whisperx.load_model(model_name, device, compute_type=compute_type, language=language)
    result = model.transcribe(audio, batch_size=8)

    align_model, meta = whisperx.load_align_model(language_code=language, device=device)
    aligned = whisperx.align(result["segments"], align_model, meta, audio, device,
                             return_char_alignments=False)

    words: list[dict] = []
    for seg in aligned.get("segments", []):
        for w in seg.get("words", []):
            # wav2vec2 drops timings for tokens it cannot place — a word with no start is
            # exactly the melisma/silence case, and it must not be treated as time zero.
            if w.get("start") is None or w.get("end") is None:
                continue
            words.append({"word": w.get("word", ""), "start": float(w["start"]), "end": float(w["end"])})
    return words


def heard_tokens(raw: list[dict]) -> list[dict]:
    """Raw recognised words -> the token stream `reconcile` matches; a word with no token is dropped."""
    return [{"token": tok, "start": w["start"], "end": w["end"]}
            for w in raw if (tok := word_token(w.get("word", "")))]


def transcribe(stem: Path, device: str, model_name: str, compute_type: str,
               language: str = "en") -> list[dict]:
    """The token stream for a stem: `heard_tokens(recognise(...))`."""
    return heard_tokens(recognise(stem, device, model_name, compute_type, language))


TOOL_PACKAGES = ("whisperx", "faster-whisper", "demucs", "torch")


def tool_versions(names=TOOL_PACKAGES) -> dict:
    """Installed version of each package, or None for one that is not installed."""
    from importlib import metadata
    out = {}
    for n in names:
        try:
            out[n] = metadata.version(n)
        except metadata.PackageNotFoundError:
            out[n] = None
    return out


def write_words(stem_out: Path, record: dict) -> Path:
    """Write `<stem_out>.words.json`, the timeline's sibling, in the fixture format."""
    path = stem_out.with_suffix(".words.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


def replay(record: dict, entries: list[tuple[str, str]], min_match: float) -> list[tlmod.Line]:
    """Re-run reconcile on a written words file: no GPU, no venv."""
    return reconcile(entries, heard_tokens(record["words"]), record["duration"], min_match)


def reconcile(entries: list[tuple[str, str]], words: list[dict], duration: float,
              min_match: float) -> list[tlmod.Line]:
    """Map recognised words onto the KNOWN lines by sequence alignment.

    The recognised stream and the authored stream are both flattened to token lists and paired
    (`_pairing`); each authored token inherits the time of the recognised token it matched.
    A line's span is then the first and last matched token within it.

    This is why alignment-of-known-text beats blind transcription: a mis-heard word costs one token
    out of a line, not a wrong lyric in the output.
    """
    known_tokens: list[str] = []
    owner: list[int] = []            # known_tokens[i] belongs to line owner[i]
    for li, (_section, text) in enumerate(entries):
        for tok in normalize(text):
            known_tokens.append(tok)
            owner.append(li)

    heard = [w["token"] for w in words]

    # time[j] = timing of known token j, where matched
    times: dict[int, tuple[float, float]] = {}
    for i, j in _pairing(heard, known_tokens):
        times[j] = (words[i]["start"], words[i]["end"])

    per_line: dict[int, list[tuple[float, float]]] = {}
    counts: dict[int, int] = {}
    for j, li in enumerate(owner):
        counts[li] = counts.get(li, 0) + 1
        if j in times:
            per_line.setdefault(li, []).append(times[j])

    lines: list[tlmod.Line] = []
    for li, (section, text) in enumerate(entries):
        hits = per_line.get(li, [])
        ratio = len(hits) / max(1, counts.get(li, 1))
        if hits and ratio >= min_match:
            start, end = min(h[0] for h in hits), max(h[1] for h in hits)
            conf = "high"
        else:
            start = end = None            # filled by interpolation below
            conf = "low"
        lines.append(tlmod.Line(index=li, section=section, text=text,
                                start=start if start is not None else -1.0,
                                end=end if end is not None else -1.0,
                                confidence=conf))

    _interpolate_unmatched(lines, duration)
    _enforce_monotonic(lines, duration)
    return lines


def _pairing(heard: list[str], known: list[str]) -> list[tuple[int, int]]:
    """(heard index, known index) pairs: difflib's blocks, or a longest common subsequence when it
    matches strictly more tokens.

    difflib binds its longest block first, so a fuller second rendition of a repeated section can take
    the first rendition's sheet text and leave everything after it unmatched. Where difflib is already
    maximal its pairing is kept unchanged.
    """
    blocks = difflib.SequenceMatcher(a=heard, b=known, autojunk=False).get_matching_blocks()
    pairs = [(i + k, j + k) for i, j, n in blocks for k in range(n)]
    lcs = _lcs_pairs(heard, known)
    return lcs if len(lcs) > len(pairs) else pairs


def _lcs_pairs(heard: list[str], known: list[str]) -> list[tuple[int, int]]:
    """A longest common subsequence as increasing (i, j) pairs; of the maximal ones, the one matching
    the earliest sheet tokens (take a match on an optimal path, else skip a heard token, else a known)."""
    n, m = len(heard), len(known)
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        row, nxt = best[i], best[i + 1]
        for j in range(m - 1, -1, -1):
            row[j] = nxt[j + 1] + 1 if heard[i] == known[j] else max(nxt[j], row[j + 1])
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if heard[i] == known[j] and best[i][j] == best[i + 1][j + 1] + 1:
            pairs.append((i, j)); i += 1; j += 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def _interpolate_unmatched(lines: list[tlmod.Line], duration: float) -> None:
    """Give unmatched lines a placeholder span between their nearest matched neighbours.

    A line that could not be matched is still a line that was sung — dropping it would produce a
    timeline that is silently missing content, which is worse than one that is visibly uncertain.
    It keeps `confidence == "low"` so nothing downstream mistakes it for a measurement.
    """
    n = len(lines)
    for i, ln in enumerate(lines):
        if ln.start >= 0:
            continue
        prev_end = next((lines[k].end for k in range(i - 1, -1, -1) if lines[k].start >= 0), 0.0)
        nxt_start = next((lines[k].start for k in range(i + 1, n) if lines[k].start >= 0), duration)
        gap = max(0.0, nxt_start - prev_end)
        run = [k for k in range(i, n) if lines[k].start < 0]
        run = run[:1] + [k for k in run[1:] if k == run[run.index(k) - 1] + 1]
        share = gap / (len(run) + 1) if run else gap
        pos = run.index(i) if i in run else 0
        ln.start = round(prev_end + share * pos, 3)
        ln.end = round(min(duration, ln.start + max(share, 0.5)), 3)


def _enforce_monotonic(lines: list[tlmod.Line], duration: float) -> None:
    """Lyrics are sung in order; a timeline that says otherwise is wrong, not interesting.

    Clamps rather than discards, so a single bad word timing degrades one line instead of
    invalidating the run — and the affected lines are already marked or become visibly short.
    """
    floor = 0.0
    for ln in lines:
        ln.start = round(max(ln.start, floor), 3)
        ln.end = round(min(max(ln.end, ln.start + 0.2), duration), 3)
        floor = ln.start
    for i in range(len(lines) - 1):
        if lines[i].end > lines[i + 1].start:
            lines[i].end = round(max(lines[i].start + 0.2, lines[i + 1].start), 3)
    lines[-1].end = round(min(duration, max(lines[-1].end, lines[-1].start + 0.2)), 3)


def probe_duration(audio: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(audio)],
                         capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def main() -> None:
    here = Path(__file__).parent
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--audio", required=True)
    ap.add_argument("--lyrics", required=True, help="the authored sheet — an INPUT, never re-derived")
    ap.add_argument("--out", default=None)
    ap.add_argument("--work", default=None, help="scratch dir for stems")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--language", default="en", help="the language the song is sung in (Whisper's code)")
    ap.add_argument("--model", default=None,
                    help=f"faster-whisper model for the ASR pass (default {ENGLISH_MODEL} for en, "
                         f"{MULTILINGUAL_MODEL} otherwise)")
    ap.add_argument("--compute-type", default="int8")
    ap.add_argument("--min-match", type=float, default=MIN_MATCH,
                    help="fraction of a line's tokens that must match for `high` confidence")
    ap.add_argument("--skip-separation", action="store_true",
                    help="align against the raw mix — the labelled CONTROL, not a shortcut")
    args = ap.parse_args()

    try:
        model = resolve_model(args.language, args.model)
    except ValueError as e:
        raise SystemExit(str(e))
    audio = Path(args.audio)
    entries = tlmod.parse_lyric_sheet(Path(args.lyrics).read_text())
    duration = probe_duration(audio)
    work = Path(args.work) if args.work else here / "outputs" / "work"

    t0 = time.time()
    if args.skip_separation:
        stem, route_note = audio, "raw mix (control — no source separation)"
    else:
        stem = separate_vocals(audio, work, args.device)
        route_note = "demucs htdemucs vocal stem"
    t_sep = time.time() - t0

    t1 = time.time()
    raw = recognise(stem, args.device, model, args.compute_type, args.language)
    t_asr = time.time() - t1
    route = "demucs-whisperx" if not args.skip_separation else "whisperx-rawmix"
    stem_out = Path(args.out) if args.out else audio.with_suffix("").with_name(audio.stem + "_posthoc")

    # Written before reconcile, so a run that fails later still leaves what it heard.
    w = write_words(stem_out, {
        "audio": audio.name, "duration": duration, "language": args.language, "model": model,
        "compute_type": args.compute_type, "device": args.device, "route": route,
        "demucs_shifts": None if args.skip_separation else DEMUCS_SHIFTS, "min_match": args.min_match,
        "lyrics": args.lyrics, "versions": tool_versions(), "words": raw})
    print(f"  wrote {w}")

    words = heard_tokens(raw)
    lines = reconcile(entries, words, duration, args.min_match)
    n_low = sum(1 for l in lines if l.confidence == "low")

    tl = tlmod.Timeline(
        audio=audio.name, duration=round(duration, 3),
        route=route,
        lines=lines,
        notes=run_notes(route_note, model, args.language, len(words), len(lines) - n_low, len(lines),
                        args.min_match, t_sep, t_asr))

    j, l = tlmod.write(tl, stem_out)
    print(f"\n  wrote {j}\n  wrote {l}")
    print(f"  {len(words)} words recognised; {len(lines) - n_low} high / {n_low} low confidence")
    print(f"  separation {t_sep:.0f}s, asr+align {t_asr:.0f}s, total {time.time() - t0:.0f}s")
    if n_low:
        print("  LOW-CONFIDENCE lines (interpolated, review these):")
        for ln in lines:
            if ln.confidence == "low":
                print(f"    [{ln.start:6.2f}] {ln.text}")
    for row in tlmod.format_repeat_consistency(tlmod.repeat_consistency(tl)):
        print(f"  {row}")


if __name__ == "__main__":
    main()
