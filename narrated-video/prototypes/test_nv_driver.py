#!/usr/bin/env python3
"""End-to-end checks for nv_driver.py without a model: owner recordings made of sine tones, a stub
aligner that spaces the known words evenly over each take. Plain `python3 test_nv_driver.py`; needs ffmpeg.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import nv_driver as D

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


class StubTools(D.Tools):
    """Real owner-recorded takes; words spread evenly over each take instead of WhisperX."""

    def preflight(self, sc):
        return []

    def bed(self, cue, path):
        tone(path, 220, cue["gen_length"])
        self.beds = getattr(self, "beds", 0) + 1

    def align(self, sections, records, out):
        res = {}
        for sec in sections:
            words, dur = sec.text.words, records[sec.id]["duration"]
            step = (dur - 0.4) / len(words)
            written = [{"text": w.text, "start": round(0.2 + i * step, 3), "end": round(0.2 + (i + 0.8) * step, 3),
                        "confidence": "high"} for i, w in enumerate(words)]
            res[sec.id] = {"section": sec.id, "spoken": [], "written": written}
            (out / "alignment").mkdir(parents=True, exist_ok=True)
            (out / "alignment" / f"{sec.id}.json").write_text(json.dumps(res[sec.id]))
        return res


def ff(*a):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *a], check=True)


def tone(path, freq, seconds=8.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    ff("-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={seconds}", "-af", "volume=0.3",
       str(path))


def script(tmp, three=False, b_text="Alpha beta gamma delta epsilon zeta."):
    secs = [{"id": "A", "narration": "One two three four five six seven eight. [[a2]] Nine ten eleven twelve "
                                     "thirteen fourteen.",
             "shots": [{"id": "a1", "kind": "card", "title": "First"},
                       {"id": "a2", "kind": "capture", "record": "anything"}]}]
    if three:
        secs.append({"id": "B", "narration": b_text, "shots": [{"id": "b0", "kind": "card", "title": "Second"}]})
    secs.append({"id": "C", "duration": 3.0, "shots": [{"id": "c1", "kind": "card", "title": "End"}]})
    p = tmp / ("three.script.json" if three else "t.script.json")
    p.write_text(json.dumps({"name": "t", "voice": {"backend": "owner-recorded"}, "sections": secs}))
    return p


def frames(video):
    out = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(video), "-map", "0:v", "-f",
                          "framemd5", "-"], check=True, capture_output=True, text=True).stdout
    return [ln.rsplit(",", 1)[1] for ln in out.splitlines() if not ln.startswith("#")]


def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        out = tmp / "run"
        tone(out / "recordings" / "A.flac", 330)
        sp = script(tmp)
        st = D.run(sp, out, tools=StubTools())
        stages = st["stages"]
        check("one call runs every stage", all(stages.get(s, {}).get("status") == "done" for s in
                                                ("preflight", "narration", "alignment", "layout", "cards", "render")),
              str({k: v["status"] for k, v in stages.items()}))
        check("run.json records it", json.loads((out / "run.json").read_text())["stages"]["render"]["status"] == "done")
        for f in ("manifest.json", "capture-sheet.md", "t.srt", "t.mp4"):
            check(f"the run writes {f}", (out / f).is_file())
        m1 = json.loads((out / "manifest.json").read_text())
        check("a missing capture is a slate", [s["kind"] for s in m1["shots"]] == ["card", "slate", "card"],
              str([s["kind"] for s in m1["shots"]]))
        check("the first run makes every segment and section",
              (stages["render"]["segments_made"], stages["render"]["sections_made"]) == (3, 2), str(stages["render"]))
        man1, srt1, fr1 = (out / "manifest.json").read_bytes(), (out / "t.srt").read_bytes(), frames(out / "t.mp4")

        st = D.run(sp, out, tools=StubTools())
        s2 = st["stages"]
        check("an unchanged re-run reuses the take and the alignment",
              s2["narration"]["sections"] == {"A": "reused"} and s2["alignment"]["sections"] == {"A": "reused"},
              f"{s2['narration']} {s2['alignment']}")
        check("an unchanged re-run renders no segment or section",
              (s2["render"]["segments_made"], s2["render"]["sections_made"]) == (0, 0), str(s2["render"]))
        check("the manifest and SRT are byte-identical", (out / "manifest.json").read_bytes() == man1
              and (out / "t.srt").read_bytes() == srt1)
        check("the video's decoded frames are identical", frames(out / "t.mp4") == fr1)

        (out / "captures").mkdir(exist_ok=True)
        ff("-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=8", "-pix_fmt", "yuv420p", str(out / "captures" / "a2.mp4"))
        st = D.run(sp, out, tools=StubTools())
        s3 = st["stages"]
        m3 = json.loads((out / "manifest.json").read_text())
        check("an added capture replaces its slate", m3["shots"][1]["kind"] == "capture")
        check("an added capture makes one segment and one section, reusing the rest",
              (s3["render"]["segments_made"], s3["render"]["segments_reused"], s3["render"]["sections_made"],
               s3["render"]["sections_reused"]) == (1, 2, 1, 1), str(s3["render"]))
        check("an added capture reuses the voice", s3["narration"]["sections"] == {"A": "reused"}
              and s3["alignment"]["sections"] == {"A": "reused"})

        # the owner re-records a capture under the same name: its segment and section are made again
        ff("-f", "lavfi", "-i", "mandelbrot=s=1920x1080:r=30", "-t", "8", "-pix_fmt", "yuv420p",
           str(out / "captures" / "a2.mp4"))
        st = D.run(sp, out, tools=StubTools())
        check("a re-recorded capture (same name) re-renders its segment and section",
              (st["stages"]["render"]["segments_made"], st["stages"]["render"]["sections_made"]) == (1, 1),
              str(st["stages"]["render"]))

        tone(out / "recordings" / "A.flac", 440)     # same length, different audio
        st = D.run(sp, out, tools=StubTools())
        check("a changed recording re-makes its take", st["stages"]["narration"]["sections"] == {"A": "made"},
              str(st["stages"]["narration"]))

        # a longer recording moves every boundary in its section: same shots, new lengths, new segments
        tone(out / "recordings" / "A.flac", 440, 9.5)
        try:
            st = D.run(sp, out, tools=StubTools())
            check("a longer take re-makes its section's segments at their new lengths",
                  st["stages"]["render"]["segments_made"] == 2 and st["stages"]["render"]["sections_made"] == 1,
                  str(st["stages"]["render"]))
        except Exception as e:
            check("a longer take re-makes its section's segments at their new lengths", False,
                  f"{type(e).__name__}: {e}")

        st = D.run(sp, out, force=True, tools=StubTools())
        s4 = st["stages"]
        check("force makes everything again", s4["narration"]["sections"] == {"A": "made"}
              and s4["render"]["segments_reused"] == 0 and s4["render"]["sections_reused"] == 0, str(s4["render"]))

        # final refuses the slate a draft allows, and run.json records the failure
        out2 = tmp / "run2"
        tone(out2 / "recordings" / "A.flac", 330)
        try:
            D.run(sp, out2, final=True, tools=StubTools())
            check("a final run with a slate refuses", False, "rendered")
        except Exception as e:
            st = json.loads((out2 / "run.json").read_text())["stages"]
            check("a final run with a slate refuses at render, recorded in run.json",
                  isinstance(e, D.ERRORS) and st.get("render", {}).get("status") == "failed"
                  and "slate" in st["render"].get("error", ""), f"{type(e).__name__}: {e} {st.get('render')}")

        # a missing recording fails narration and stops the run
        out3 = tmp / "run3"
        try:
            D.run(sp, out3, tools=StubTools())
            check("a missing recording refuses", False, "ran")
        except Exception as e:
            st = json.loads((out3 / "run.json").read_text())["stages"]
            check("a missing recording fails narration, naming the path",
                  isinstance(e, D.ERRORS) and st.get("narration", {}).get("status") == "failed"
                  and "recordings" in st["narration"].get("error", ""), f"{type(e).__name__}: {e} {st}")
            check("... and no later stage runs", "layout" not in st and not (out3 / "manifest.json").exists())

        # a text change re-voices only its section
        out4 = tmp / "run4"
        tone(out4 / "recordings" / "A.flac", 330)
        tone(out4 / "recordings" / "B.flac", 550, 5.0)
        D.run(script(tmp, three=True), out4, tools=StubTools())
        st = D.run(script(tmp, three=True, b_text="Alpha beta gamma delta epsilon eta."), out4, tools=StubTools())
        check("editing one section's text re-makes only that section's take and alignment",
              st["stages"]["narration"]["sections"] == {"A": "reused", "B": "made"}
              and st["stages"]["alignment"]["sections"] == {"A": "reused", "B": "made"}, str(st["stages"]["narration"]))

        # a cached segment deleted by hand is made again
        cache = out4 / "work" / "cache"
        victim = sorted(cache.glob("seg_*.mp4"))[0]
        victim.unlink()
        st = D.run(script(tmp, three=True, b_text="Alpha beta gamma delta epsilon eta."), out4, tools=StubTools())
        check("a deleted cache file is made again", st["stages"]["render"]["segments_made"] == 1 and victim.exists(),
              str(st["stages"]["render"]))

    # the bed stage: made once, reused, made again when the bed's seed changes
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        out5 = tmp / "run5"
        tone(out5 / "recordings" / "A.flac", 330)

        def bed_script(seed):
            p = script(tmp)
            data = json.loads(p.read_text())
            data["beds"] = {"m": {"tags": "instrumental, soft pads", "seed": seed}}
            data["sections"][0]["bed"] = "m"
            p.write_text(json.dumps(data))
            return p
        tools = StubTools()
        st = D.run(bed_script(1), out5, tools=tools)
        check("the bed stage makes a missing bed", st["stages"]["bed"]["cues"] == {"cue0": "made"} and tools.beds == 1,
              str(st["stages"].get("bed")))
        st = D.run(bed_script(1), out5, tools=tools)
        check("an unchanged bed is reused", st["stages"]["bed"]["cues"] == {"cue0": "reused"} and tools.beds == 1)
        st = D.run(bed_script(2), out5, tools=tools)
        check("a changed seed makes the bed again", st["stages"]["bed"]["cues"] == {"cue0": "made"} and tools.beds == 2)
        check("the render reports loudness on target", abs(st["stages"]["render"]["loudness_i"] + 16) <= 1,
              str(st["stages"]["render"]))
        st = D.run(bed_script(2), out5, force=True, tools=tools)
        check("force makes the bed again", st["stages"]["bed"]["cues"] == {"cue0": "made"} and tools.beds == 3)

    # the default bed tool, without a GPU: empty lyrics, the cue's tags and seed, the keyed checkpoint
    import comfy_client
    import generate_song as GS
    seen = {}
    real_gen, real_open = GS.generate, D.urllib.request.urlopen

    def fake_generate(server, t, seed, out_dir, checkpoint=None, **kw):
        seen.update(t=t, seed=seed, checkpoint=checkpoint, server=server)
        f = Path(out_dir) / "made.flac"
        tone(f, 220, 1.0)
        return f, 1.0, {"truncated": False}
    GS.generate, D.urllib.request.urlopen = fake_generate, (lambda *a, **k: None)
    try:
        with tempfile.TemporaryDirectory() as d:
            cue = {"key": "k" * 24, "gen_length": 30, "spec": {"tags": "instrumental pads", "bpm": 70, "key": "C major",
                                                                "seed": 9}}
            target = Path(d) / "beds" / "kkk.flac"
            D.Tools().bed(cue, target)
            check("the default bed tool sends empty lyrics and the cue's tags, seed and length",
                  seen["t"]["lyrics"] == "" and seen["t"]["tags"] == "instrumental pads" and seen["seed"] == 9
                  and seen["t"]["seconds"] == 30, str(seen))
            check("... with the checkpoint the bed key names", seen["checkpoint"] == D.R.NM.CHECKPOINT)
            check("... to the ComfyUI server music-video uses", seen["server"] == comfy_client.DEFAULT_SERVER)
            check("... and writes the bed and its recipe at the key path",
                  target.is_file() and target.with_suffix(".json").is_file())
    finally:
        GS.generate, D.urllib.request.urlopen = real_gen, real_open

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all nv_driver checks passed")


if __name__ == "__main__":
    main()
