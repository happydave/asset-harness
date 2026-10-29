#!/usr/bin/env python3
"""Checks for nv_layout.py, all pure: hand-made takes and alignments, an injected capture probe.
Plain `python3 test_nv_layout.py`."""
import json
import sys
import tempfile
from pathlib import Path

import nv_layout as L
import nv_script as S

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


def make(tmp: Path, s1b_kind="capture"):
    (tmp / "still.png").write_bytes(b"png")
    s1b = {"id": "s1b", "kind": s1b_kind, "record": "the pump running"} if s1b_kind == "capture" else \
          {"id": "s1b", "kind": "kenburns", "asset": "still.png"}
    d = {"name": "t", "voice": {"backend": "owner-recorded"}, "sections": [
        {"id": "s1", "narration": "Zero one [[s1b]] two three.",
         "shots": [{"id": "s1a", "kind": "card", "title": "Hello"}, s1b]},
        {"id": "s2", "duration": 4.0,
         "shots": [{"id": "s2a", "kind": "still", "asset": "still.png", "duration": 2.5},
                   {"id": "s2b", "kind": "card", "title": "End", "duration": 1.5}]}]}
    p = tmp / "t.script.json"
    p.write_text(json.dumps(d))
    return S.load(p)


def al(starts, conf=None):
    words = ["Zero", "one", "two", "three."]
    conf = conf or ["high"] * 4
    return {"s1": {"written": [{"text": w, "start": s, "end": s + 0.3, "confidence": c}
                               for w, s, c in zip(words, starts, conf)]}}


def rec(take):
    return {"s1": {"path": "narration/s1.wav", "duration": take, "paragraph_offsets": [0.0]}}


def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        run = tmp / "run"
        run.mkdir()
        sc = make(tmp, "kenburns")
        m = L.layout(sc, rec(10.0), al([0.4, 1.0, 3.0, 3.6]), run)
        sh = {s["id"]: s for s in m["shots"]}
        secs = {s["id"]: s for s in m["sections"]}
        check("a narrated section is lead-in + take + tail", secs["s1"]["end"] == 11.3, str(secs["s1"]))
        check("its voice starts after the lead-in", secs["s1"]["voice_start"] == 0.5)
        check("a cued shot starts lead-in + word - 0.15 s", sh["s1b"]["start"] == 3.35, str(sh["s1b"]))
        check("the first shot starts with the section", sh["s1a"]["start"] == 0.0 and sh["s1a"]["end"] == 3.35)
        check("the next section starts where the last ended", secs["s2"]["start"] == 11.3)
        check("a silent section's shots take their durations",
              (sh["s2a"]["start"], sh["s2a"]["end"], sh["s2b"]["end"]) == (11.3, 13.8, 15.3), str(m["shots"]))
        check("the video is the sum of its sections", m["duration"] == 15.3)
        starts = [s["start"] for s in m["shots"]]
        check("shots partition the video: start at 0, each end is the next start, last ends at the duration",
              starts[0] == 0.0 and all(a["end"] == b["start"] for a, b in zip(m["shots"], m["shots"][1:]))
              and m["shots"][-1]["end"] == m["duration"])
        check("the cue word is recorded on its shot", sh["s1b"]["cue_word"] == "two")
        check("words carry absolute times", m["words"][2] == {"section": "s1", "text": "two", "start": 3.5,
                                                              "end": 3.8, "confidence": "high"}, str(m["words"][2]))
        check("a card gets its generated image path", sh["s1a"]["asset"] == "cards/s1a.png"
              and sh["s1a"]["card"] == {"title": "Hello", "subtitle": ""})
        check("a still resolves relative to the script",
              (run / sh["s2a"]["asset"]).resolve() == (tmp / "still.png").resolve(), sh["s2a"]["asset"])
        check("output is 1920x1080 at 30 fps", (m["size"], m["fps"]) == ([1920, 1080], 30))
        check("the captions, joined, are the section's written words in order",
              " ".join(" ".join(c["lines"]) for c in m["captions"]) == "Zero one two three.", str(m["captions"]))
        check("captions take their times from the words", m["captions"][0]["start"] == m["words"][0]["start"])

        sc_top = make(tmp, "kenburns")
        sc_top.sections[0].shots[1].captions = "top"
        mt = L.layout(sc_top, rec(10.0), al([0.4, 1.0, 3.0, 3.6]), run)
        s1b_start = next(s["start"] for s in mt["shots"] if s["id"] == "s1b")
        tops = [c for c in mt["captions"] if c["placement"] == "top"]
        check("a top shot's words get top captions, starting at or after the shot",
              tops and tops[0]["start"] >= s1b_start and tops[0]["lines"] == ["two three."], str(mt["captions"]))
        check("a shot carries its caption placement into the manifest",
              next(s for s in mt["shots"] if s["id"] == "s1b")["captions"] == "top")

        # even split when a silent section gives no durations
        sc2 = make(tmp, "kenburns")
        for s in sc2.sections[1].shots:
            s.duration = None
        m2 = L.layout(sc2, rec(10.0), al([0.4, 1.0, 3.0, 3.6]), run)
        sh2 = {s["id"]: s for s in m2["shots"]}
        check("a silent section without durations splits evenly", sh2["s2a"]["end"] - sh2["s2a"]["start"] == 2.0)

        # minimum shot length
        try:
            L.layout(sc, rec(10.0), al([0.4, 0.5, 0.65, 3.6]), run)
            check("a 1.0 s shot refuses", False, "laid out")
        except L.LayoutError as e:
            check("a 1.0 s shot refuses, naming it", "'s1a'" in str(e), str(e))
        try:
            L.layout(sc, rec(10.0), al([0.4, 0.5, 1.25, 3.6]), run)
            check("a 1.6 s shot lays out", True)
        except L.LayoutError as e:
            check("a 1.6 s shot lays out", False, str(e))

        # a cue on a low-confidence word
        lowal = al([0.4, 1.0, 3.0, 3.6], ["high", "high", "low", "high"])
        m3 = L.layout(sc, rec(10.0), lowal, run)
        check("a low-confidence cue lays out with a warning", any("'s1b'" in w for w in m3["warnings"]), str(m3["warnings"]))
        check("a caption on a low-confidence word is flagged in the warnings",
              any(w.startswith("caption at") for w in m3["warnings"]), str(m3["warnings"]))
        try:
            L.layout(sc, rec(10.0), lowal, run, final=True)
            check("a low-confidence cue refuses under final", False, "laid out")
        except L.LayoutError as e:
            check("a low-confidence cue refuses under final", "low-confidence" in str(e), str(e))
        check("a high-confidence cue carries no warning", m["warnings"] == [], str(m["warnings"]))

        # the capture sheet: take 8.05 s leaves s1b a 6.0 s slot
        sc4 = make(tmp, "capture")
        caps = run / "captures"
        caps.mkdir()
        cases = []
        for label, length, inp in (("no file", None, 0.0), ("5.0 s", 5.0, 0.0), ("7.0 s", 7.0, 0.0),
                                   ("7.0 s from 2.0", 7.0, 2.0), ("0.02 s short", 5.98, 0.0),
                                   ("0.05 s short", 5.95, 0.0)):
            for f in caps.iterdir():
                f.unlink()
            if length is not None:
                (caps / "s1b.mp4").write_bytes(b"x")
            sc4.sections[0].shots[1].in_point = inp
            mm = L.layout(sc4, rec(8.05), al([0.4, 1.0, 3.0, 3.6]), run, capture_duration=lambda p, n=length: n)
            cases.append((label, mm))
        row = cases[0][1]["captures"][0]
        check("a 6.0 s slot asks for 10 s", (row["slot"], row["required"]) == (6.0, 10), str(row))
        check("no file: missing", row["status"] == "missing")
        s1b = next(s for s in cases[0][1]["shots"] if s["id"] == "s1b")
        check("a missing capture becomes a slate with its own card", s1b["kind"] == "slate"
              and s1b["asset"] == "cards/s1b.png" and s1b["card"]["record"] == "the pump running", str(s1b))
        check("a 5.0 s file: too short", cases[1][1]["captures"][0]["status"] == "too short")
        check("a 7.0 s file: ready", cases[2][1]["captures"][0]["status"] == "ready")
        check("a 7.0 s file from in-point 2.0: too short", cases[3][1]["captures"][0]["status"] == "too short")
        check("within one frame of the slot counts as ready, as the renderer accepts it",
              cases[4][1]["captures"][0]["status"] == "ready", str(cases[4][1]["captures"][0]))
        check("more than one frame short is too short", cases[5][1]["captures"][0]["status"] == "too short")
        s1b_ok = next(s for s in cases[2][1]["shots"] if s["id"] == "s1b")
        check("a found capture stays a capture, path relative to the run", s1b_ok["kind"] == "capture"
              and s1b_ok["asset"] == "captures/s1b.mp4", str(s1b_ok))
        sheet = L.capture_sheet(cases[1][1])
        check("the sheet lists the shot, what to record, slot, required and status",
              "| s1b | s1 | the pump running | 6.0 | 10 | 0 | too short (5.0 s after in-point) |" in sheet, sheet)

        # a missing still is an error, not a slate
        (tmp / "still.png").unlink()
        try:
            L.layout(sc, rec(10.0), al([0.4, 1.0, 3.0, 3.6]), run)
            check("a missing still refuses", False, "laid out")
        except L.LayoutError as e:
            check("a missing still refuses, naming the shot", "'s1b'" in str(e) or "'s2a'" in str(e), str(e))

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all nv_layout checks passed")


if __name__ == "__main__":
    main()
