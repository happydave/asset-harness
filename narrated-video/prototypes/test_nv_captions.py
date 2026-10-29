#!/usr/bin/env python3
"""Checks for nv_captions.py, all pure. Plain `python3 test_nv_captions.py`."""
import sys

import nv_captions as K

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


def words(text, start=0.0, step=0.4, section="s1", low=()):
    out, t = [], start
    for i, w in enumerate(text.split()):
        out.append({"section": section, "text": w, "start": round(t, 3), "end": round(t + step - 0.05, 3),
                    "confidence": "low" if i in low else "high"})
        t += step
    return out


SEC = [{"id": "s1", "start": 0.0, "end": 100.0}]
SHOT = [{"start": 0.0, "end": 100.0, "captions": "bottom"}]


def texts(cues):
    return [" ".join(c["lines"]) for c in cues]


def main():
    c = K.build(words("The truck is full. KI5 built it."), SHOT, SEC)
    check("a sentence end closes a cue", texts(c) == ["The truck is full.", "KI5 built it."], str(texts(c)))
    check("a written form stays written", "KI5" in texts(c)[1])

    long = words(" ".join(["abcdef"] * 20) + ".")
    c = K.build(long, SHOT, SEC)
    check("no cue has more than 2 lines", all(len(x["lines"]) <= 2 for x in c), str([x["lines"] for x in c]))
    check("no line is over 42 characters", all(len(ln) <= 42 for x in c for ln in x["lines"]))
    check("a 20-word sentence keeps every word, in order", " ".join(texts(c)) == " ".join(w["text"] for w in long))

    slow = words("one two three four five six seven eight nine ten.", step=0.9)
    c = K.build(slow, SHOT, SEC)
    spans = [round(x["end"] - x["start"], 2) for x in c]
    first_last = [(g[0], g[-1]) for g in [x["lines"] for x in c]]
    check("a 9 s sentence splits so no cue's words span over 6 s", len(c) >= 2 and all(
        s <= K.MAX_SPAN + K.HOLD for s in spans), f"{spans} {first_last}")

    comma = words("We drove the long way round the lake, past the farm, and then the truck began to "
                  "slow down badly.")
    c = K.build(comma, SHOT, SEC)
    check("a forced split prefers the comma in the second half", texts(c)[0].endswith("farm,"), str(texts(c)))

    two = words("No full stop here", section="s1") + words("Second section starts.", start=5.0, section="s2")
    secs = [{"id": "s1", "start": 0.0, "end": 3.0}, {"id": "s2", "start": 3.0, "end": 9.0}]
    c = K.build(two, SHOT, secs)
    check("a cue never crosses a section", texts(c) == ["No full stop here", "Second section starts."], str(texts(c)))
    check("the last cue of a section ends by the section's end", c[0]["end"] <= 3.0, str(c[0]))

    shots = [{"start": 0.0, "end": 1.0, "captions": "bottom"}, {"start": 1.0, "end": 100.0, "captions": "top"}]
    c = K.build(words("Left side then right side here."), shots, SEC)   # "right" is the first word after 1.0 s
    check("a placement change splits a cue at the first word under the new shot",
          [x["placement"] for x in c] == ["bottom", "top"] and texts(c) == ["Left side then", "right side here."],
          str(c))

    def one(ws, nxt=None):
        g = [{"section": "s1", "text": t, "start": a, "end": b, "confidence": "high"} for t, a, b in ws]
        if nxt is not None:
            g.append({"section": "s1", "text": "Next.", "start": nxt, "end": nxt + 0.3, "confidence": "high"})
        return K.build(g, SHOT, SEC)
    # a 1.0 s word, so the 0.8 s minimum cannot produce the same end as the hold
    check("a cue ends 0.3 s after its last word", one([("Done.", 1.0, 2.0)], 2.6)[0]["end"] == 2.3)
    check("a cue ends at the next cue's start if that is sooner", one([("Done.", 1.0, 2.0)], 2.1)[0]["end"] == 2.1)
    check("a short cue is held to 0.8 s", one([("Hi.", 5.0, 5.2)])[0]["end"] == 5.8)
    check("a low-confidence word flags its cue", K.build(words("A b c.", low=(1,)), SHOT, SEC)[0]["low"]
          and not K.build(words("A b c."), SHOT, SEC)[0]["low"])

    cues = [{"start": 3725.05, "end": 3727.5, "lines": ["KI5 built", "the truck"], "placement": "bottom"},
            {"start": 3728.0, "end": 3729.0, "lines": ["hidden"], "placement": "off"},
            {"start": 3730.0, "end": 3731.0, "lines": ["{x} a\\b"], "placement": "top"}]
    s = K.srt(cues)
    check("SRT times are HH:MM:SS,mmm", "1\n01:02:05,050 --> 01:02:07,500\nKI5 built\nthe truck" in s, s)
    check("SRT keeps an off cue", "3\n" in s and "hidden" in s)
    a = K.ass(cues)
    check("ASS joins lines with \\N", "KI5 built\\Nthe truck" in a)
    check("ASS leaves out an off cue", "hidden" not in a)
    check("ASS uses the Top style for a top cue", ",Top,,0,0,0,,\\{x\\} a\\" + K.WORD_JOINER + "b" in a,
          [ln for ln in a.splitlines() if "Top,," in ln])
    check("ASS escapes braces so they cannot open an override", "{x}" not in a.split("[Events]")[1])
    check("ASS times are H:MM:SS.cc", "Dialogue: 0,1:02:05.05,1:02:07.50,Bottom" in a)
    check("drawable is false when every cue is off", not K.drawable([cues[1]]) and K.drawable(cues))
    check("a 50-character word stands on its own line", K.wrap(["x" * 50, "y"]) == ["x" * 50, "y"])

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all nv_captions checks passed")


if __name__ == "__main__":
    main()
