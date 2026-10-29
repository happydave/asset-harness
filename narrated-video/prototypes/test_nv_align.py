#!/usr/bin/env python3
"""Checks for nv_align.py. Plain `python3 test_nv_align.py`.

The mapping checks are pure. The integration check needs narrated-video/.venv (Kokoro) and
music-video/.venv (WhisperX) and skips, saying so, without either.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import nv_align as A
import nv_script as S
import nv_voices as V

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


def speech_bounds(path):
    """First and last non-silent instants (-40 dB, 0.1 s), from ffmpeg's silencedetect."""
    err = subprocess.run(["ffmpeg", "-nostdin", "-i", str(path), "-af", "silencedetect=n=-40dB:d=0.1",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    first = ends[0] if starts and starts[0] == 0 else 0.0
    return first, starts[-1] if starts and starts[-1] > first else None


def main():
    text = S.parse_narration("s", "The tank truck. KI5 built it.", {"KI5": "K I five"})
    toks = text.spoken_tokens
    check("eight spoken tokens", toks == ["The", "tank", "truck.", "K", "I", "five", "built", "it."], str(toks))
    raw = [{"word": "The", "start": 0.2, "end": 0.3, "score": 0.9},
           {"word": "tank", "start": 0.4, "end": 0.6, "score": 0.9},
           {"word": "truck.", "start": 0.7, "end": 1.0, "score": 0.9},
           {"word": "K"},                                                    # untimed
           {"word": "I", "start": 1.6, "end": 1.7, "score": 0.8},
           {"word": "five", "start": 1.8, "end": 2.0, "score": 0.2},         # timed, scored low
           {"word": "built", "start": 2.1, "end": 2.4, "score": 0.9},
           {"word": "it.", "start": 2.5, "end": 2.7, "score": 0.9}]
    spans = [{"text": " ".join(toks), "start": 0.0, "end": 3.0}]
    m = A.map_words(text, spans, raw)
    sp = m["spoken"]
    check("an untimed word is low", sp[3]["confidence"] == "low")
    check("an untimed word starts midway between its neighbours' starts", sp[3]["start"] == 1.15, str(sp[3]))
    check("a word scored below 0.3 is low", sp[5]["confidence"] == "low")
    check("a word scored 0.8 is high", sp[4]["confidence"] == "high")
    ki5 = next((w for w in m["written"] if w["text"] == "KI5"), None)
    check("a lexicon word keeps its written form", ki5 is not None, str([w["text"] for w in m["written"]]))
    ki5 = ki5 or {"start": None, "end": None, "confidence": None}
    check("a written word starts at its first spoken token", ki5["start"] == 1.15, str(ki5))
    check("a written word ends at its last spoken token", ki5["end"] == 2.0, str(ki5))
    check("a written word with a low token is low", ki5["confidence"] == "low")
    built = next(w for w in m["written"] if w["text"] == "built")
    check("a written word with only high tokens is high", built["confidence"] == "high")
    check("one written entry per written word", [w["text"] for w in m["written"]]
          == ["The", "tank", "truck.", "KI5", "built", "it."])
    try:
        A.map_words(text, spans, raw[:-1])
        check("a result one word short raises", False, "accepted")
    except Exception as e:  # only the count refusal counts
        check("a result one word short raises", isinstance(e, A.AlignError) and "7 words for 8" in str(e),
              f"{type(e).__name__}: {e}")

    # untimed words at a span's start interpolate from the span's start, not the previous span
    two = S.parse_narration("s", "Alpha beta.\n\nGamma delta.", {})
    spans2 = [{"text": "Alpha beta.", "start": 0.0, "end": 2.0}, {"text": "Gamma delta.", "start": 2.0, "end": 4.0}]
    raw2 = [{"word": "Alpha", "start": 0.1, "end": 0.5, "score": 0.9}, {"word": "beta.", "start": 0.6, "end": 1.0, "score": 0.9},
            {"word": "Gamma"}, {"word": "delta.", "start": 3.0, "end": 3.5, "score": 0.9}]
    m2 = A.map_words(two, spans2, raw2)
    check("an untimed first word of a span interpolates from the span start",
          m2["spoken"][2]["start"] == 2.5, str(m2["spoken"][2]))

    sec2 = S.from_dict({"voice": {"backend": "owner-recorded"}, "sections": [
        {"id": "s", "narration": "Alpha beta.\n\nGamma delta.", "shots": [{"id": "a", "kind": "card", "title": "T"}]}]}).sections[0]
    check("spans run from each paragraph's offset to the next, the last to the take's end",
          A.spans_for(sec2, {"paragraph_offsets": [0.0, 2.4], "duration": 4.1})
          == [{"text": "Alpha beta.", "start": 0.0, "end": 2.4}, {"text": "Gamma delta.", "start": 2.4, "end": 4.1}])
    check("a single recording is one span over the whole section",
          A.spans_for(sec2, {"paragraph_offsets": [0.0], "duration": 4.1})
          == [{"text": "Alpha beta. Gamma delta.", "start": 0.0, "end": 4.1}])

    real_py = A.WHISPERX_PY
    A.WHISPERX_PY = Path("/nonexistent/music-video/.venv/bin/python")
    try:
        A.align([sec2], {"s": {"path": "x.wav", "paragraph_offsets": [0.0], "duration": 1.0}}, Path("."))
        check("a missing WhisperX venv refuses", False, "aligned")
    except Exception as e:  # only an AlignError naming the venv passes
        check("a missing WhisperX venv refuses, naming music-video/.venv",
              isinstance(e, A.AlignError) and "music-video" in str(e), f"{type(e).__name__}: {e}")
    finally:
        A.WHISPERX_PY = real_py

    if not (V.KOKORO_PY.exists() and A.WHISPERX_PY.exists()):
        print("  SKIP alignment integration: needs narrated-video/.venv and music-video/.venv")
    else:
        sc = S.from_dict({"voice": {"backend": "kokoro-local", "voice": "af_heart", "seed": 5},
                          "lexicon": {"KI5": "K I five"},
                          "sections": [{"id": "s1", "narration": "The tank truck carries water. KI5 built the truck.",
                                        "shots": [{"id": "a", "kind": "card", "title": "T"}]}]})
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            rec = V.take(sc.sections[0], sc.voice, run)
            al = A.align(sc.sections, {"s1": rec}, run)["s1"]
            ws = al["written"]
            starts = [w["start"] for w in ws]
            check("every written word gets a start", all(s is not None for s in starts), str(starts))
            check("starts strictly increase", all(a < b for a, b in zip(starts, starts[1:])), str(starts))
            water = next(w for w in ws if w["text"] == "water.")
            ki5 = next(w for w in ws if w["text"] == "KI5")
            check("KI5 starts after 'water.' ends", ki5["start"] >= water["end"], f"{ki5} {water}")
            # the take carries Kokoro's leading and trailing silence, so compare with where speech is
            first, last = speech_bounds(run / rec["path"])
            check("the first word starts within 0.1 s of the speech onset", abs(ws[0]["start"] - first) <= 0.1,
                  f"{ws[0]['start']} vs {first}")
            check("the last word ends within 0.25 s of the speech end",
                  last is not None and abs(ws[-1]["end"] - last) <= 0.25, f"{ws[-1]['end']} vs {last}")
            check("the alignment is written to alignment/s1.json", (run / "alignment" / "s1.json").is_file())

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all nv_align checks passed")


if __name__ == "__main__":
    main()
