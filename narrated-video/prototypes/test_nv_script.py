#!/usr/bin/env python3
"""Checks for nv_script.py: loading, the lexicon map, cues, and every refusal. Plain `python3 test_nv_script.py`."""
import copy
import json
import sys
import tempfile
from pathlib import Path

import nv_script as S

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


def refuses(name, d, needle):
    """The script must refuse, and the message must name the offending id or field."""
    try:
        S.from_dict(d)
    except S.ScriptError as e:
        check(name, needle in str(e), f"message {str(e)!r} lacks {needle!r}")
        return
    except Exception as e:  # a crash is not a refusal
        check(name, False, f"raised {type(e).__name__}: {e}")
        return
    check(name, False, "loaded")


BASE = {
    "name": "t",
    "voice": {"backend": "kokoro-local", "voice": "af_heart", "seed": 3},
    "lexicon": {"KI5": "K I five"},
    "sections": [
        {"id": "s1", "heading": "One",
         "narration": "The tank truck from KI5, rebuilt. [[s1b]] It pumps water.\n\n"
                      "A second paragraph. [[s1c]]Then the weight.",
         "shots": [{"id": "s1a", "kind": "card", "title": "Tanks"},
                   {"id": "s1b", "kind": "capture", "record": "the pump running"},
                   {"id": "s1c", "kind": "kenburns", "asset": "shot.png"}]},
        {"id": "s2", "duration": 4.0,
         "shots": [{"id": "s2a", "kind": "still", "asset": "a.png", "duration": 2.0},
                   {"id": "s2b", "kind": "card", "title": "End", "duration": 2.0}]},
    ],
}


def mutate(fn):
    d = copy.deepcopy(BASE)
    fn(d)
    return d


def main():
    sc = S.from_dict(copy.deepcopy(BASE))
    s1 = sc.sections[0]
    t = s1.text
    check("two sections load", [s.id for s in sc.sections] == ["s1", "s2"])
    check("narrated and silent sections are told apart", not s1.silent and sc.sections[1].silent)
    check("defaults for lead-in and tail", (s1.lead_in, s1.tail) == (0.5, 0.8))
    check("paragraphs split on the blank line", len(t.paragraphs) == 2, str(t.paragraphs))
    written = [w.text for w in t.words]
    check("cue markers are not words", "[[s1b]]" not in " ".join(written) and "It" in written, str(written))
    ki5 = next(w for w in t.words if w.text == "KI5,")
    check("a lexicon word keeps its punctuation in writing", ki5.text == "KI5,")
    spoken = t.spoken_tokens
    check("a lexicon word is spoken as its expansion, punctuation on the last token",
          [spoken[i] for i in ki5.spoken] == ["K", "I", "five,"], str([spoken[i] for i in ki5.spoken]))
    check("spoken text carries the expansion", "from K I five, rebuilt." in t.paragraphs[0], t.paragraphs[0])
    check("cue s1b resolves to the word it precedes", t.words[t.cues["s1b"]].text == "It")
    check("a cue glued to its word resolves too", t.words[t.cues["s1c"]].text == "Then")
    check("cue s1c is in paragraph 2", t.words[t.cues["s1c"]].paragraph == 1)
    check("spoken indices cover every token once",
          sorted(i for w in t.words for i in w.spoken) == list(range(len(spoken))))
    check("kokoro voice keeps its seed", sc.voice == {"backend": "kokoro-local", "voice": "af_heart",
                                                      "seed": 3, "speed": 1.0}, str(sc.voice))

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "x.script.json"
        p.write_text(json.dumps(BASE))
        check("load reads a file and keeps its path", S.load(p).path == p.resolve())
        bad = Path(d) / "bad.json"
        bad.write_text("{not json")
        try:
            S.load(bad)
            check("non-JSON refuses", False, "loaded")
        except S.ScriptError as e:
            check("non-JSON refuses, naming the path", "bad.json" in str(e), str(e))
        try:
            S.load(Path(d) / "missing.json")
            check("a missing script refuses", False, "loaded")
        except S.ScriptError as e:
            check("a missing script refuses, naming the path", "missing.json" in str(e), str(e))

    refuses("duplicate section id", mutate(lambda d: d["sections"][1].update(id="s1")), "'s1'")
    refuses("duplicate shot id", mutate(lambda d: d["sections"][1]["shots"][0].update(id="s1a")), "'s1a'")
    refuses("section with no shots", mutate(lambda d: d["sections"][1].update(shots=[])), "'s2'")
    refuses("narration and duration both", mutate(lambda d: d["sections"][0].update(duration=3.0)), "'s1'")
    refuses("neither narration nor duration", mutate(lambda d: d["sections"][1].pop("duration")), "'s2'")
    refuses("cue naming an unknown shot",
            mutate(lambda d: d["sections"][0].update(narration=d["sections"][0]["narration"]
                                                     .replace("A second", "A [[nope]]second"))),
            "[[nope]] names no shot")
    refuses("cue naming another section's shot",
            mutate(lambda d: d["sections"][0].update(narration=d["sections"][0]["narration"]
                                                     .replace("[[s1c]]", "[[s1c]]Then [[s2a]]"))), "s2a")
    refuses("first shot cued",
            mutate(lambda d: d["sections"][0].update(narration="[[s1a]] " + d["sections"][0]["narration"])),
            "s1a")
    refuses("a later shot not cued",
            mutate(lambda d: d["sections"][0].update(narration=d["sections"][0]["narration"]
                                                     .replace("[[s1c]]", ""))), "s1c")
    refuses("a shot cued twice",
            mutate(lambda d: d["sections"][0].update(narration=d["sections"][0]["narration"]
                                                     + " [[s1b]]again")), "'s1b' is cued twice")
    refuses("two cues on one word",
            mutate(lambda d: d["sections"][0].update(
                narration="One [[s1b]] [[s1c]]two three.")), "all start on word")
    refuses("cues out of shot order",
            mutate(lambda d: d["sections"][0].update(
                narration="One [[s1c]] two three [[s1b]] four.")), "out of shot order")
    refuses("a cue not followed by a word",
            mutate(lambda d: d["sections"][0].update(narration=d["sections"][0]["narration"]
                                                     .replace("[[s1c]]Then the weight.", "Then. [[s1c]]"))),
            "not followed by a word")
    refuses("still without an asset", mutate(lambda d: d["sections"][1]["shots"][0].pop("asset")), "s2a")
    refuses("kenburns without an asset", mutate(lambda d: d["sections"][0]["shots"][2].pop("asset")), "s1c")
    refuses("unknown kind", mutate(lambda d: d["sections"][0]["shots"][2].update(kind="hologram")), "hologram")
    refuses("unknown backend", mutate(lambda d: d["voice"].update(backend="cloud")), "cloud")
    refuses("capture without what to record", mutate(lambda d: d["sections"][0]["shots"][1].pop("record")),
            "s1b")
    refuses("card without a title", mutate(lambda d: d["sections"][0]["shots"][0].pop("title")), "s1a")
    refuses("silent durations for some shots only",
            mutate(lambda d: d["sections"][1]["shots"][1].pop("duration")), "some shots but not all")
    refuses("silent durations summing 0.1 s over",
            mutate(lambda d: d["sections"][1]["shots"][1].update(duration=2.1)), "'s2'")
    try:
        S.from_dict(mutate(lambda d: d["sections"][1]["shots"][1].update(duration=2.04)))
        check("silent durations 0.04 s over load", True)
    except S.ScriptError as e:
        check("silent durations 0.04 s over load", False, str(e))
    refuses("a duration on a narrated section's shot",
            mutate(lambda d: d["sections"][0]["shots"][1].update(duration=2.0)), "s1b")
    refuses("no sections", mutate(lambda d: d.update(sections=[])), "no sections")
    top = S.from_dict(mutate(lambda d: d["sections"][0]["shots"][1].update(captions="top")))
    check("a shot's caption placement loads", top.sections[0].shots[1].captions == "top")
    check("caption placement defaults to bottom", sc.sections[0].shots[0].captions == "bottom")
    withbed = mutate(lambda d: (d.update(beds={"m": {"tags": "Instrumental, ambient pads", "seed": 4}}),
                                d["sections"][0].update(bed="m")))
    sb = S.from_dict(withbed)
    check("a bed and a section naming it load", sb.sections[0].bed == "m" and sb.beds["m"]["seed"] == 4
          and sb.beds["m"]["gain_db"] == -20.0, str(sb.beds))
    refuses("a bed without `instrumental` in its tags",
            mutate(lambda d: (d.update(beds={"m": {"tags": "ambient, pads"}}), d["sections"][0].update(bed="m"))),
            "'m'")
    refuses("a section naming an unknown bed", mutate(lambda d: d["sections"][0].update(bed="nope")), "nope")
    gd = S.from_dict(mutate(lambda d: d["sections"][0]["shots"][1].update(game_db=-10)))
    check("a capture keeps its game_db, others default to -14",
          gd.sections[0].shots[1].game_db == -10.0 and sc.sections[0].shots[1].game_db == -14.0)
    mx = S.from_dict(mutate(lambda d: d.update(mix={"target_lufs": -14})))
    check("mix settings override their defaults", mx.mix == {"target_lufs": -14.0, "true_peak": -1.0, "voice_db": 0.0},
          str(mx.mix))
    refuses("an unknown mix setting", mutate(lambda d: d.update(mix={"loudness": -14})), "loudness")
    refuses("an unknown caption placement", mutate(lambda d: d["sections"][0]["shots"][1].update(captions="side")),
            "'s1b'")

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all nv_script checks passed")


if __name__ == "__main__":
    main()
