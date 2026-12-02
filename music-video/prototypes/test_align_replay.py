#!/usr/bin/env python3
"""Replays recorded ASR word lists through align_posthoc.reconcile. Plain `python3 test_align_replay.py`.

No GPU and no venv: the fixtures in fixtures/asr_words/ are WhisperX's words for three Clamor takes,
one live Clamor run and one German take (PROVENANCE.md there). The German and live lists are in the
format the aligner writes beside every timeline, `<stem>.words.json`. These checks pin what reconcile
does with them today, so a reconcile change that loses a chorus, steals it, or pushes lines into the
tail shows here.
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import align_posthoc as ap
import timeline as T

FAILURES: list[str] = []


def check(label, cond, detail=""):
    print(f"{'ok  ' if cond else 'FAIL'} {label}{'' if cond else '  — ' + str(detail)}")
    if not cond:
        FAILURES.append(label)


HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures" / "asr_words"
ENTRIES = T.parse_lyric_sheet(json.loads((HERE / "inputs" / "clamor_hold_the_line.song.json").read_text())["lyrics"])
CHORUS_1, CHORUS_2 = range(4, 8), range(12, 16)


def load(name):
    return json.loads((FIX / name).read_text())


def replay(d, words=None):
    return ap.reconcile(ENTRIES, d["words"] if words is None else words, d["duration"], ap.MIN_MATCH)


def high(lines):
    return sum(1 for l in lines if l.confidence == "high")


def chorus_1_in_window(lines):
    return all(lines[i].confidence == "high" and lines[i].start >= 23.0 and lines[i].end <= 35.0 for i in CHORUS_1)


def nothing_in_tail(lines):
    """Every interpolated line ends by the start of the last measured line, and chorus 2 is measured."""
    last_high = max(l.start for l in lines if l.confidence == "high")
    return (all(l.end <= last_high for l in lines if l.confidence == "low")
            and all(lines[i].confidence == "high" for i in CHORUS_2))


def digest(d, lines):
    tl = T.Timeline(audio=d["audio"], duration=d["duration"], route="demucs-whisperx", lines=lines)
    return hashlib.sha256(T.to_json(tl).encode()).hexdigest()


check("sheet has 16 lines", len(ENTRIES) == 16, len(ENTRIES))

# --- seed 702 (the WI 1180 machine pick) -----------------------------------------------------------
d702 = load("clamor_seed702_run.words.json")
l702 = replay(d702)
check("702: chorus 1 aligned high inside 23-35 s", chorus_1_in_window(l702),
      [(l702[i].start, l702[i].end, l702[i].confidence) for i in CHORUS_1])
check("702: no line interpolated into the tail", nothing_in_tail(l702),
      [(l.index, l.start, l.end, l.confidence) for l in l702])

# Without the words heard during chorus 1, reconcile binds chorus 1's text to the next chorus heard: the
# extra one this take sings at 34.6-45.8 s. The window check must see that.
unheard = [w for w in d702["words"] if not 24.5 <= w["start"] < 34.5]
stolen = replay(d702, unheard)
check("702 with chorus 1 unheard: chorus 1 is bound to the sung extra chorus (11/16)", high(stolen) == 11
      and 34.0 <= stolen[4].start < 46.0, (high(stolen), [(l.index, l.start, l.confidence) for l in stolen]))
check("702 with chorus 1 unheard: the window check fails", not chorus_1_in_window(stolen))
# The same input through difflib's pairing alone is the September failure: chorus 1 bound to chorus 2 and
# verse 2 and chorus 2 squeezed into the tail. The tail check must see it.
_real_lcs = ap._lcs_pairs
ap._lcs_pairs = lambda heard, known: []
try:
    squeezed = replay(d702, unheard)
finally:
    ap._lcs_pairs = _real_lcs
check("702 with chorus 1 unheard, difflib only: the steal squeezes the tail (8/16)", high(squeezed) == 8, high(squeezed))
check("702 with chorus 1 unheard, difflib only: the tail check fails", not nothing_in_tail(squeezed))

# --- seed 701 (the WI 1180 run's re-pick) and WI 1001's file -------------------------------------------
d701 = load("clamor_seed701_run.words.json")
l701 = replay(d701)
check("701 run take: at least 12/16 high", high(l701) >= 12, high(l701))
d1001 = load("clamor_seed701_wi1001.words.json")
l1001 = replay(d1001)
check("WI 1001 file: 16/16 high", high(l1001) == 16, high(l1001))
iv = [[round(l1001[i + 1].start - l1001[i].start, 3) for i in r[:-1]] for r in (CHORUS_1, CHORUS_2)]
check("WI 1001 file: the two choruses agree within 0.1 s per interval",
      all(abs(a - b) <= 0.1 for a, b in zip(*iv)), iv)

# --- the timelines themselves are what reconcile wrote before WI 1277 ----------------------------------
PINNED = {"clamor_seed701_run.words.json": ("111e97bac2f2f05e129ef40f516f0de660286e1be88c7560e4773028b630c7dd", l701),
          "clamor_seed702_run.words.json": ("047198508e72a3eaecc022d01dc287ac9915079cc4306fb98be4360c88999b6b", l702),
          "clamor_seed701_wi1001.words.json": ("40c4f13ff86864bcac163deec25ee888a9f2c431bc15d5e1c9378d146044309a", l1001)}
for name, (want, lines) in PINNED.items():
    check(f"{name}: timeline bytes unchanged", digest(load(name), lines) == want)

# --- the live 93-word list: the September steal, recorded by the aligner itself --------------------------
d93 = load("clamor_seed702_live93.words.json")
l93 = ap.replay(d93, ENTRIES, ap.MIN_MATCH)
# The words show chorus 1's last word, "tonight", ending at 35.287 s, so its end bound is 35.5 s, not 35.
check("live 93: chorus 1 aligned high, starting inside 23-35 s and ending by 35.5 s (12/16)",
      high(l93) == 12 and all(l93[i].confidence == "high" and 23.0 <= l93[i].start <= 35.0 and l93[i].end <= 35.5
                              for i in CHORUS_1), (high(l93), [(l.index, l.start, l.end, l.confidence) for l in l93]))
check("live 93: nothing interpolated into the tail", nothing_in_tail(l93), [(l.index, l.start, l.confidence) for l in l93])

# --- German: raw words through the aligner's own token rule (WI 2866) --------------------------------------
dde = load("namen_im_stein_4613_de.words.json")
de_entries = T.parse_lyric_sheet((FIX / "namen_im_stein.lyrics.txt").read_text())
de_words = ap.heard_tokens(dde["words"])
# The German list is in the format the aligner writes, so it replays through the same entry point.
lde = ap.replay(dde, de_entries, ap.MIN_MATCH)
check("de: Namen im Stein 4613 aligns at least 20/21 high", len(lde) == 21 and high(lde) >= 20, high(lde))
sheet_tokens = [t for _, text in de_entries for t in ap.normalize(text)]
check("de: the sheet's für is one token (166 tokens, four für)",
      len(sheet_tokens) == 166 and sheet_tokens.count("für") == 4, (len(sheet_tokens), sheet_tokens.count("für")))
check("de: no split-off f or r in either stream",
      not {"f", "r"} & set(sheet_tokens) and not {"f", "r"} & {w["token"] for w in de_words})
check("de: the heard für reaches reconcile whole", sum(w["token"] == "für" for w in de_words) >= 4,
      sum(w["token"] == "für" for w in de_words))
check("de: timeline bytes unchanged (pinned before WI 2891)",
      digest(dde, lde) == "301448fc3dd7ca9942a17d3c99905cc69b378d810240ec5cba0c7ced6f855b84", digest(dde, lde))

print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED: {FAILURES}")
    sys.exit(1)
print("all align replay checks passed")
