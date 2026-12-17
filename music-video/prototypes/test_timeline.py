#!/usr/bin/env python3
"""Regression checks for timeline.py. Plain `python3 test_timeline.py`, no pytest.

Follows the repo's existing check convention (cf. 2d/prototypes/test_build_atlas.py): a script that
exits non-zero on failure, so it works as a gate without adding a dependency.

What is worth testing here is the *conversion and validation* logic, which is why it lives in
timeline.py rather than inside the interactive tap loop — a tool that can only be exercised by a
human at a keyboard cannot be regression-tested at all.
"""
import sys
import tempfile
from pathlib import Path

import timeline as T

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILS.append(name)


def raises(name, fn, exc=T.TimelineError):
    try:
        fn()
    except exc:
        print(f"  ok   {name}")
        return
    except Exception as e:  # wrong exception type is still a failure
        print(f"  FAIL {name} (raised {type(e).__name__}: {e})")
        FAILS.append(name)
        return
    print(f"  FAIL {name} (no exception)")
    FAILS.append(name)


SHEET = """[verse]
first line here
second line here

[chorus]
third line here
fourth line here
"""


def entries():
    return T.parse_lyric_sheet(SHEET)


def demo(taps=(1.0, 5.0, 9.0, 13.0), duration=20.0):
    return T.taps_to_timeline(entries(), list(taps), duration, audio="demo.flac")


print("parse_lyric_sheet")
e = entries()
check("drops blank lines and section tags", len(e) == 4, f"got {len(e)}")
check("carries section per line", [s for s, _ in e] == ["verse", "verse", "chorus", "chorus"])
check("keeps line text verbatim", e[0][1] == "first line here")
check("section names lowercased", T.parse_lyric_sheet("[Chorus]\nx")[0][0] == "chorus")
check("untagged leading lines get 'unknown'", T.parse_lyric_sheet("loose line")[0][0] == "unknown")


def parsed(name, sheet, want):
    got = T.parse_lyric_sheet(sheet)
    check(f"tag: {name}", got == want, got)


for _tag in ("bridge - spoken, low", "bridge - slow, minor"):
    parsed(f"[{_tag}] is a tag, and the lines under it carry it", f"[verse]\na b\n[{_tag}]\nc d\ne f",
           [("verse", "a b"), (_tag, "c d"), (_tag, "e f")])
for _tag in ("verse: 2/3", "outro (x2). it's over", "chorus \u2013 loud", 'verse + choir & strings: "loud" 120%!',
             "br\u00fccke", "1st verse", "2",
             '"loud" chorus', "(softly)", "\u526f\u6b4c", "verse\tone", "bridge - spoken low and very close to the microphone, no drums"):
    parsed(f"[{_tag}] is a tag", f"[verse]\na b\n[{_tag}]\nc d", [("verse", "a b"), (_tag, "c d")])
parsed("the label is lower case, without the space round it", "  [ Bridge - Spoken, Low ]  \na b", [("bridge - spoken, low", "a b")])
parsed("a capital outside ASCII is lowered", "[\u00dcBERGANG]\na b", [("\u00fcbergang", "a b")])
parsed("a direction on its own line labels the lines after it",
       "[verse]\na\n[instrumental]\nb\n[softly, almost spoken]\nc\n[oh, oh]\nd\n[instrumental, 8 bars]",
       [("verse", "a"), ("instrumental", "b"), ("softly, almost spoken", "c"), ("oh, oh", "d")])
for _name, _lines in (
        ("an unclosed bracket is a lyric line", ["[bridge - spoken, low", "bridge - spoken, low]"]),
        ("a line with more than one pair of brackets is a lyric line",
         ["we hold [hold] the line", "[hey] we go", "we go [hey]", "[hey] we go [hey]", "[hey [hey]]", "[hey [hey]", "[hey] hey]", "[chorus] [x2]", "[[verse]]", "[verse]:", "[verse]."]),
        ("brackets with no letter or digit are a lyric line", ["[]", "[ ]", "[...]", "[___]"])):
    parsed(_name, "\n".join(["[verse]", *_lines]), [("verse", ln) for ln in _lines])
# The tags without a comma in the recorded sheets.
for _tag in ("bridge - soft", "bridge - spoken low", "bridge - whispered", "bridge", "chorus - anthemic", "chorus - full choir",
             "chorus", "intro - a cappella", "intro", "outro - whispered", "outro", "pre-chorus", "verse"):
    parsed(f"recorded tag [{_tag}]", f"[{_tag}]\na b", [(_tag, "a b")])

print("\ntaps_to_timeline")
tl = demo()
check("one line per lyric line", len(tl.lines) == 4)
check("start is the tap", tl.lines[0].start == 1.0)
check("end is the NEXT tap, not a fixed span", tl.lines[0].end == 5.0)
check("last line ends at audio duration", tl.lines[-1].end == 20.0)
check("indices are sequential", [l.index for l in tl.lines] == [0, 1, 2, 3])
check("tapped lines are confidence=owner", all(l.confidence == "owner" for l in tl.lines))
check("sections survive the conversion", tl.lines[2].section == "chorus")
check("spans are contiguous (no gaps)",
      all(tl.lines[i].end == tl.lines[i + 1].start for i in range(len(tl.lines) - 1)))

print("\ntaps_to_timeline — refusals")
raises("partial take (too few taps) is refused", lambda: demo(taps=(1.0, 5.0)))
raises("too many taps is refused", lambda: demo(taps=(1.0, 5.0, 9.0, 13.0, 17.0)))
raises("a tap beyond the audio is refused", lambda: demo(taps=(1.0, 5.0, 9.0, 99.0)))
raises("out-of-order taps are refused", lambda: demo(taps=(1.0, 9.0, 5.0, 13.0)))
raises("duplicate taps (zero-length line) are refused", lambda: demo(taps=(1.0, 5.0, 5.0, 13.0)))
raises("a final tap at the very end (zero-length last line) is refused",
       lambda: demo(taps=(1.0, 5.0, 9.0, 20.0)))

print("\nvalidate")
raises("empty timeline is refused",
       lambda: T.validate(T.Timeline(audio="a", duration=10, route="r", lines=[])))
raises("unknown confidence is refused",
       lambda: T.validate(T.Timeline(audio="a", duration=10, route="r",
                                     lines=[T.Line(0, "verse", "x", 1, 2, "guessed")])))
raises("empty line text is refused",
       lambda: T.validate(T.Timeline(audio="a", duration=10, route="r",
                                     lines=[T.Line(0, "verse", "   ", 1, 2)])))
raises("negative start is refused",
       lambda: T.validate(T.Timeline(audio="a", duration=10, route="r",
                                     lines=[T.Line(0, "verse", "x", -1, 2)])))
raises("non-positive audio duration is refused",
       lambda: T.validate(T.Timeline(audio="a", duration=0, route="r",
                                     lines=[T.Line(0, "verse", "x", 0, 1)])))
check("low confidence is allowed (automated routes must be able to flag doubt)",
      T.validate(T.Timeline(audio="a", duration=10, route="r",
                            lines=[T.Line(0, "verse", "x", 1, 2, "low")])) is None)

print("\nround-trip")
rt = T.from_json(T.to_json(demo()))
check("json round-trip preserves line count", len(rt.lines) == 4)
check("json round-trip preserves times", (rt.lines[1].start, rt.lines[1].end) == (5.0, 9.0))
check("json round-trip preserves route", rt.route == "owner-tap")

print("\nLRC")
lrc = T.to_lrc(demo())
check("has an LRC stamp per line", lrc.count("[00:") >= 4, lrc)
check("stamps are mm:ss.xx", "[00:01.00]first line here" in lrc, lrc)
check("stamps past a minute roll over correctly",
      "[01:05.50]" in T.to_lrc(T.taps_to_timeline(entries(), [1, 2, 3, 65.5], 70.0, audio="a")))
check("route is recorded in the header", "owner-tap" in lrc)

print("\nwrite")
with tempfile.TemporaryDirectory() as d:
    j, l = T.write(demo(), Path(d) / "song")
    check("writes .timeline.json", j.exists() and j.name == "song.timeline.json")
    check("writes .lrc", l.exists() and l.name == "song.lrc")
    check("written json reloads", len(T.from_json(j.read_text()).lines) == 4)

print("\nrepeat_consistency")
CH = ["Hold the line, hold the line", "Take what we can carry", "One more street, one more night", "We are going home"]


def song(chorus_starts, verse_texts=("a b", "c d"), low=(), extra=()):
    """verse, chorus, verse, chorus[, chorus …]; low = global line indices to mark low."""
    lines, t = [], 1.0
    for ci, starts in enumerate(chorus_starts):
        vt = verse_texts[min(ci, len(verse_texts) - 1)]
        for k in range(2):
            lines.append((("verse", f"{vt} {k}"), t)); t += 2.0
        for txt, s in zip(CH, starts):
            lines.append((("chorus", txt), s))
        t = starts[-1] + 3.0
    for e in extra:
        lines.append(e)
    tl = T.Timeline(audio="a.flac", duration=400.0, route="demucs-whisperx", lines=[])
    for i, ((sec, txt), s) in enumerate(lines):
        tl.lines.append(T.Line(index=i, section=sec, text=txt, start=round(s, 3), end=round(s + 0.5, 3),
                               confidence="low" if i in low else "high"))
    return tl


C1 = [23.90, 26.92, 29.24, 32.08]            # WI 1001's published chorus starts
C2 = [56.62, 59.60, 61.90, 64.72]
r = T.repeat_consistency(song([C1, C2], verse_texts=("first verse", "second verse")))
check("WI 1001 choruses: one repeated section, the chorus", [x["section"] for x in r] == ["chorus"], r)
check("WI 1001 choruses: max difference 0.04 s over 3/3", r and r[0]["max_difference"] == 0.04
      and (r[0]["measured"], r[0]["comparable"]) == (3, 3), r)
check("WI 1001 choruses: per-interval differences 0.04/0.02/0.02", r and r[0]["differences"] == [[0.04, 0.02, 0.02]], r)
check("verses with different text are not compared", all(x["section"] != "verse" for x in r))
same_verse = T.repeat_consistency(song([C1, C2], verse_texts=("same", "same")))
check("verses with the same text are compared", sorted(x["section"] for x in same_verse) == ["chorus", "verse"], same_verse)

# chorus 2's second line is interpolated, at a placeholder start far from where it was sung
low = song([C1, C2], low=(9,))             # lines 8-11 are chorus 2
low.lines[9].start = 63.40
r = T.repeat_consistency(low)
check("a low line: the two intervals touching it are unmeasured", r and r[0]["differences"] == [[None, None, 0.02]], r)
check("a low line: max over the measured interval only, 1/3", r and r[0]["max_difference"] == 0.02
      and (r[0]["measured"], r[0]["comparable"]) == (1, 3), r)
all_low = T.repeat_consistency(song([C1, C2], low=(8, 9, 10, 11)))
check("every interval unmeasured: max is None", all_low and all_low[0]["max_difference"] is None and all_low[0]["measured"] == 0, all_low)

C3 = [90.00, 93.10, 95.42, 98.26]            # intervals 3.10/2.32/2.84: 0.08 from chorus 1, 0.12 from chorus 2
r = T.repeat_consistency(song([C1, C2, C3]))
check("three renditions: two comparisons, each against the first",
      r and r[0]["differences"] == [[0.04, 0.02, 0.02], [0.08, 0.0, 0.0]], r)
check("three renditions: x3 in the printed line", T.format_repeat_consistency(r)[0].startswith("chorus x3:"), r)

single = song([C1, C2], extra=[(("outro", "Home"), 70.0), (("bridge", "x"), 72.0), (("outro", "Home"), 74.0)])
check("a one-line repeated section is skipped", [x["section"] for x in T.repeat_consistency(single)] == ["chorus"])
check("no repeated section: empty report, nothing printed",
      T.repeat_consistency(demo()) == [] and T.format_repeat_consistency([]) == [])
check("printed: measured",
      T.format_repeat_consistency(T.repeat_consistency(song([C1, C2]))) == ["chorus x2: max interval difference 0.04 s over 3/3 intervals"])
check("printed: unmeasured", T.format_repeat_consistency(all_low) == ["chorus x2: unmeasured (low lines)"])

# a performance direction on one rendition's tag ("[chorus - full choir]", aldmark_das_siebte_feuer) is the same section
directed = song([C1, C2])
for ln in directed.lines[8:12]:
    ln.section = "chorus - full choir"
r = T.repeat_consistency(directed)
check("a directed rendition is compared under its base label",
      [x["section"] for x in r] == ["chorus"] and r[0]["differences"] == [[0.04, 0.02, 0.02]], r)
pre = song([C1, C2])
for ln in pre.lines[8:12]:
    ln.section = "pre-chorus"
check("a hyphenated label is not a direction: pre-chorus is not chorus", T.repeat_consistency(pre) == [], T.repeat_consistency(pre))

# --- sheet_departures: the song stage's veto rule, one case each side of the limit ---------------------
def _rep(*sections):
    return [{"section": name, "renditions": [], "differences": [], "max_difference": d,
             "measured": 0 if d is None else 3, "comparable": 3} for name, d in sections]


check("departure limit is 2.0 s", T.SHEET_DEPARTURE_S == 2.0, T.SHEET_DEPARTURE_S)
check("departure: exactly at the limit (2.00) is not a departure", T.sheet_departures(_rep(("chorus", 2.00))) == [])
check("departure: just over the limit (2.01) is a departure", T.sheet_departures(_rep(("chorus", 2.01))) == ["chorus"])
check("departure: the largest good take seen (Doon in the Deep, 1.06) is not",
      T.sheet_departures(_rep(("chorus", 1.06))) == [])
check("departure: an unmeasured section is not a departure", T.sheet_departures(_rep(("chorus", None))) == [])
check("departure: no repeated section, no departure", T.sheet_departures([]) == [])
check("departure: read per section, naming the one over the limit",
      T.sheet_departures(_rep(("chorus", 0.04), ("refrain", 3.0))) == ["refrain"])

import json
import align_posthoc as AP
_fix = Path(__file__).resolve().parent / "fixtures" / "asr_words"
_clamor = T.parse_lyric_sheet(json.loads((Path(__file__).resolve().parent / "inputs" / "clamor_hold_the_line.song.json").read_text())["lyrics"])


def _fixture_timeline(name):
    d = json.loads((_fix / name).read_text())
    words = d["words"] if "token" in d["words"][0] else AP.heard_tokens(d["words"])
    lines = AP.reconcile(_clamor, words, d["duration"], AP.MIN_MATCH)
    return T.Timeline(audio=d["audio"], duration=d["duration"], route="demucs-whisperx", lines=lines)


def _fixture_report(name):
    return T.repeat_consistency(_fixture_timeline(name))


_r702, _r701, _r1001 = (_fixture_report(n) for n in ("clamor_seed702_run.words.json", "clamor_seed701_run.words.json",
                                                      "clamor_seed701_wi1001.words.json"))
check("departure: the seed 702 fixture departs in its chorus (4.91 s)",
      T.sheet_departures(_r702) == ["chorus"] and _r702[0]["max_difference"] == 4.91, _r702)
check("departure: the seed 701 run fixture does not (0.01 s over 1/3)",
      T.sheet_departures(_r701) == [] and _r701[0]["max_difference"] == 0.01, _r701)
check("departure: the WI 1001 fixture does not (0.04 s)",
      T.sheet_departures(_r1001) == [] and _r1001[0]["max_difference"] == 0.04, _r1001)

# A bridge under a tag with a comma does not join the chorus before it, so the two choruses are compared.
_starts = (0.0, 2.0, 10.0, 12.0, 20.0, 28.0, 40.0, 42.0)
_choruses = T.parse_lyric_sheet("[chorus]\na b\nc d\n[verse]\ne f\ng h\n[chorus]\na b\nc d\n[bridge - spoken, low]\ni j\nk l")
_late = T.repeat_consistency(T.Timeline(audio="a.flac", duration=60.0, route="demucs-whisperx",
                                        lines=[T.Line(i, s, t, at, at + 1.0, "high") for i, ((s, t), at) in enumerate(zip(_choruses, _starts))]))
check("departure: a chorus before a bridge whose tag has a comma is compared (6 s late)",
      T.sheet_departures(_late) == ["chorus"] and _late[0]["max_difference"] == 6.0, _late)

# --- low_sections: the song stage's whole-section veto, one case each side of every clause -----------------
print("\nlow_sections")


def _low(sheet, *low):
    """low_sections of a timeline made from `sheet` with the lines at these indices low, the rest high."""
    lines = [T.Line(index=i, section=s, text=t, start=float(i), end=i + 1.0, confidence="low" if i in low else "high")
             for i, (s, t) in enumerate(T.parse_lyric_sheet(sheet))]
    return T.low_sections(T.Timeline(audio="a.flac", duration=100.0, route="demucs-whisperx", lines=lines), sheet)


def low_case(name, got, want):
    check(f"low section: {name}", got == want, got)


_sheet = json.loads((Path(__file__).resolve().parent / "inputs" / "clamor_hold_the_line.song.json").read_text())["lyrics"]
_shifts0 = _fixture_timeline("clamor_seed702_shifts0.words.json")
low_case("seed 702 as the aligner reads it now: verse 2", T.low_sections(_shifts0, _sheet), ["verse (2 of 2)"])
check("departure: that same read of 702 does not depart (0.12 s)",
      T.sheet_departures(T.repeat_consistency(_shifts0)) == [] and T.repeat_consistency(_shifts0)[0]["max_difference"] == 0.12)
_t701 = _fixture_timeline("clamor_seed701_run.words.json")
low_case("the 701 run, two lines low in each chorus: none",
         ([ln.index for ln in _t701.lines if ln.confidence == "low"], T.low_sections(_t701, _sheet)), ([6, 7, 14, 15], []))

low_case("two lines, both low", _low("[verse]\na b\nc d\n[chorus]\ne f", 0, 1), ["verse"])
low_case("two lines, one low: none", _low("[verse]\na b\nc d", 0), [])
low_case("one line, low: none", _low("[intro]\na b\n[verse]\nc d\ne f", 0), [])
low_case("one low line in each of two sections: none", _low("[verse]\na b\nc d\n[chorus]\ne f\ng h", 1, 2), [])
low_case("a repeated chorus is read at its own place",
         _low("[chorus]\na b\nc d\n[verse]\ne f\ng h\n[chorus]\na b\nc d", 4, 5), ["chorus (2 of 2)"])
low_case("two wholly low sections, in sheet order", _low("[verse]\na\nb\n[chorus]\nc\nd\n[bridge]\ne\nf", 0, 1, 4, 5), ["verse", "bridge"])

low_case("two verse blocks in a row are two sections", _low("[verse]\na b\nc d\n[verse]\ne f\ng h", 0, 1), ["verse (1 of 2)"])
low_case("a direction shares its base's count", _low("[chorus]\na\nb\n[chorus - full choir]\nc\nd", 2, 3), ["chorus - full choir (2 of 2)"])
low_case("a hyphen inside a label is not a direction", _low("[pre-chorus]\na\nb\n[pre-verse]\nc\nd", 0, 1), ["pre-chorus"])
low_case("numbered labels are labels of their own", _low("[verse 1]\na\nb\n[verse 2]\nc\nd", 2, 3), ["verse 2"])
low_case("a tag with no lines is not counted", _low("[verse]\n[verse]\na\nb\n[verse]\nc\nd", 2, 3), ["verse (2 of 2)"])

low_case("two sung lines and an ad-lib, all low", _low("[verse]\na b\nc d\n(ooh)", 0, 1, 2), ["verse"])
low_case("one sung line and an ad-lib, both low: none", _low("[verse]\na b\n(ooh)", 0, 1), [])
low_case("two sung lines low and a placed ad-lib: none", _low("[verse]\na b\nc d\n(ooh)", 0, 1), [])
low_case("two ad-libs of two parts each: none", _low("[outro]\n(oh), (ah)\n(hey), (yeah)", 0, 1), [])
low_case("two nested ad-libs: none", _low("[outro]\n(oh (ah))\n(hey (yeah))", 0, 1), [])
low_case("words in any script are sung", _low("[verse]\n(ooh) Ü\n(ooh) ß", 0, 1), ["verse"])
low_case("sung words between parentheses are sung", _low("[verse]\n(oh) we hold (hold)\n(hey) the line (line)", 0, 1), ["verse"])

low_case("a section tagged whispered: none", _low("[outro - whispered]\na b\nc d", 0, 1), [])
low_case("lines marked (whispered): none", _low("[outro]\n(whispered) a b\n(whispered) c d", 0, 1), [])
low_case("lines marked (Whispered): none", _low("[outro]\n(Whispered) a b\n(Whispered) c d", 0, 1), [])
low_case("a sung line that mentions a whisper is sung",
         _low("[verse]\nwe go (whispered)\nwe whisper it (whispered)", 0, 1), ["verse"])
low_case("a section tagged spoken is reported", _low("[bridge - spoken low]\na b\nc d", 0, 1), ["bridge - spoken low"])

_spoken = "[verse]\na b\n[bridge - spoken, low]\nc d\ne f"
low_case("a bridge whose tag has a comma is its own section", _low(_spoken, 1, 2), ["bridge - spoken, low"])
low_case("a whispered tag with a comma keeps its exemption: none", _low("[verse]\na b\n[outro - whispered, slow]\nc d\ne f", *range(4)), [])
low_case("a direction under a tag replaces it, a whisper included", _low("[outro - whispered]\n[slow, fading]\na b\nc d", 0, 1), ["slow, fading"])
low_case("a direction between two sung lines leaves neither part enough of them: none", _low("[verse]\na b\n[slow, fading]\nc d", 0, 1), [])
low_case("a direction after a comma is part of the base", _low("[chorus, full choir]\na\nb\n[chorus]\nc\nd", 0, 1, 2, 3),
         ["chorus, full choir", "chorus"])
low_case("a sheet with no tags: none", _low("a b\nc d\ne f", 0, 1, 2), [])
low_case("untagged leading lines are no section", _low("a b\nc d\n[verse]\ne f\ng h", 0, 1, 2, 3), ["verse"])
low_case("a section after placed untagged lines is read at its own lines", _low("a b\nc d\n[verse]\ne f\ng h", 2, 3), ["verse"])

_two = T.Timeline(audio="a.flac", duration=9.0, route="demucs-whisperx",
                  lines=[T.Line(0, "verse", "a b", 0.0, 1.0, "low"), T.Line(1, "verse", "c d", 1.0, 2.0, "low")])
low_case("the hand-built timeline matches its own sheet", T.low_sections(_two, "[verse]\na b\nc d"), ["verse"])
raises("low section: a sheet with a line more is refused", lambda: T.low_sections(_two, "[verse]\na b\nc d\ne f"))
raises("low section: a sheet with a line fewer is refused", lambda: T.low_sections(_two, "[verse]\na b"))
_tag_as_line = T.Timeline(audio="a.flac", duration=9.0, route="demucs-whisperx",
                          lines=[T.Line(i, "verse", t, float(i), i + 1.0, "low")
                                 for i, t in enumerate(["a b", "[bridge - spoken, low]", "c d", "e f"])])
raises("low section: a timeline that holds a tag as a line is refused", lambda: T.low_sections(_tag_as_line, _spoken))
raises("low section: a sheet with a changed line is refused", lambda: T.low_sections(_two, "[verse]\na b\nc x"))

print()
if FAILS:
    print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    sys.exit(1)
print("all timeline checks passed")
