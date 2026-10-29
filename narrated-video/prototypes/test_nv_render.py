#!/usr/bin/env python3
"""Checks for nv_render.py: cut placement, capture fit, short captures, final refusals, voice placement.
Plain `python3 test_nv_render.py`; needs ffmpeg. Renders an 18 s 1080p manifest of solid colours."""
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import nv_render as R

FAILS = []
COLOURS = {"red": (200, 30, 30), "green": (30, 180, 60), "yellow": (220, 200, 40), "blue": (40, 60, 200)}


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


def ff(*a):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *a], check=True)


def png(path, colour, size="1920x1080"):
    r, g, b = COLOURS[colour]
    ff("-f", "lavfi", "-i", f"color=c=0x{r:02x}{g:02x}{b:02x}:s={size}", "-frames:v", "1", str(path))


def clip(path, colour, seconds, size="1440x1080"):
    r, g, b = COLOURS[colour]
    ff("-f", "lavfi", "-i", f"color=c=0x{r:02x}{g:02x}{b:02x}:s={size}:r=60:d={seconds}", "-pix_fmt", "yuv420p",
       str(path))


def take(path, seconds):
    ff("-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}", "-af", "volume=0.3",
       "-ac", "1", "-c:a", "pcm_s16le", str(path))


def pixel(video, t, x=960, y=540):
    raw = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video),
                          "-frames:v", "1", "-vf", f"crop=2:2:{x}:{y},format=rgb24", "-f", "rawvideo", "-"],
                         check=True, capture_output=True).stdout
    return tuple(raw[:3])


def near(c, colour, tol=40):
    return all(abs(a - b) <= tol for a, b in zip(c, COLOURS[colour] if isinstance(colour, str) else colour))


def stream_len(path, kind):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", f"{kind}:0", "-show_entries",
                          "stream=duration", "-of", "default=nk=1:nw=1", str(path)], capture_output=True, text=True)
    return float(out.stdout.strip()) if out.stdout.strip() else None


def manifest(run: Path) -> dict:
    for name, colour in (("a1", "red"), ("b1", "yellow"), ("c1", "blue")):
        png(run / f"{name}.png", colour)
    (run / "captures").mkdir(exist_ok=True)
    clip(run / "captures" / "a2.mp4", "green", 9.0)
    (run / "narration").mkdir(exist_ok=True)
    take(run / "narration" / "A.wav", 10.0)
    take(run / "narration" / "B.wav", 3.0)
    return {"name": "t", "size": [1920, 1080], "fps": 30, "duration": 18.1, "final": False,
            "sections": [{"id": "A", "start": 0.0, "end": 11.3, "voice": "narration/A.wav", "voice_start": 0.5},
                         {"id": "B", "start": 11.3, "end": 15.6, "voice": "narration/B.wav", "voice_start": 11.8},
                         {"id": "C", "start": 15.6, "end": 18.1, "voice": None, "voice_start": None}],
            "shots": [{"id": "a1", "section": "A", "kind": "card", "start": 0.0, "end": 3.35, "asset": "a1.png"},
                      {"id": "a2", "section": "A", "kind": "capture", "start": 3.35, "end": 11.3,
                       "asset": "captures/a2.mp4", "in_point": 0.0},
                      {"id": "b1", "section": "B", "kind": "still", "start": 11.3, "end": 15.6, "asset": "b1.png",
                       "kb": {"zoom": "in", "pan": "c"}},
                      {"id": "c1", "section": "C", "kind": "slate", "start": 15.6, "end": 18.1, "asset": "c1.png"}],
            "words": [], "warnings": [], "captures": []}


def main():
    with tempfile.TemporaryDirectory() as d:
        run = Path(d)
        m = manifest(run)
        out = R.render(m, run, run / "t.mp4")
        expect = [("a1", "red", 0.0, 3.35), ("a2", "green", 3.35, 11.3), ("b1", "yellow", 11.3, 15.6),
                  ("c1", "blue", 15.6, 18.1)]
        for sid, colour, start, end in expect:
            t_in = start + 0.6 if start > 0 else 0.1
            check(f"{sid} shows {colour} 0.6 s after its boundary", near(pixel(out, t_in), colour),
                  f"{pixel(out, t_in)} at {t_in}")
            check(f"{sid} still shows {colour} 0.1 s before the next boundary", near(pixel(out, end - 0.1), colour),
                  f"{pixel(out, end - 0.1)} at {end - 0.1}")
        check("the dissolve into a2 has begun 0.3 s after its boundary",
              not near(pixel(out, 3.35 + 0.3), "red", 20) and not near(pixel(out, 3.35 + 0.3), "green", 20),
              str(pixel(out, 3.65)))
        v, a = stream_len(out, "v"), stream_len(out, "a")
        check("the video stream is the manifest duration +-2 frames", abs(v - 18.1) <= 2 / 30, str(v))
        check("the audio stream is there and the same length +-2 frames", a is not None and abs(a - 18.1) <= 2 / 30,
              str(a))
        check("a 4:3 capture is pillarboxed: black at the left edge", near(pixel(out, 6.0, x=100), (0, 0, 0), 20),
              str(pixel(out, 6.0, x=100)))
        check("... and its picture fills the centre", near(pixel(out, 6.0, x=960), "green"))
        with wave.open(str(run / "work" / "voice.wav")) as w:
            n = w.getnframes()
            pcm = w.readframes(n)
        check("the voice track is the video's length", n == round(18.1 * 48000), str(n))
        samples = memoryview(pcm).cast("h")
        thresh = int(32767 * 0.01)   # -40 dBFS

        def onset(lo, hi):
            for i in range(round(lo * 48000), round(hi * 48000)):
                if abs(samples[i]) > thresh:
                    return i / 48000
            return None
        for sec, start, end, vstart in (("A", 0.0, 11.3, 0.5), ("B", 11.3, 15.6, 11.8)):
            o = onset(start, end)
            check(f"section {sec}'s take begins at its voice start +-1 frame", o is not None and abs(o - vstart) <= 1 / 30,
                  f"{o} vs {vstart}")
        check("a silent section is silent", onset(15.6, 18.1) is None)

        # refusals and warnings
        bad = json.loads(json.dumps(m))
        bad["shots"][1]["start"] = 3.5
        try:
            R.render(bad, run, run / "bad.mp4")
            check("a gap between shots refuses", False, "rendered")
        except R.RenderError as e:
            check("a gap between shots refuses, naming both shots", "'a1'" in str(e) and "'a2'" in str(e), str(e))
        fin = json.loads(json.dumps(m))
        fin["final"] = True
        try:
            R.check_final(fin, run)
            check("a slate refuses under final", False, "accepted")
        except R.RenderError as e:
            check("a slate refuses under final, naming it", "'c1'" in str(e), str(e))
        check("a slate is allowed in a draft", R.check_final(m, run) == [])

        clip(run / "captures" / "short.mp4", "green", 1.0)
        png(run / "s0.png", "red")
        sm = {"name": "s", "size": [1920, 1080], "fps": 30, "duration": 5.0, "final": False,
              "sections": [{"id": "S", "start": 0.0, "end": 5.0, "voice": None, "voice_start": None}],
              "shots": [{"id": "s0", "section": "S", "kind": "card", "start": 0.0, "end": 2.0, "asset": "s0.png"},
                        {"id": "sc", "section": "S", "kind": "capture", "start": 2.0, "end": 5.0,
                         "asset": "captures/short.mp4", "in_point": 0.0}]}
        warns = R.check_final(sm, run)
        check("a 1.0 s capture in a 3.0 s slot warns in a draft", any("'sc'" in w for w in warns), str(warns))
        sout = R.render(sm, run, run / "short.mp4")
        check("... and renders, holding its last frame", near(pixel(sout, 4.8), "green"), str(pixel(sout, 4.8)))
        # a capture plays from its in-point: this clip is red for 2 s, then green
        r, g = COLOURS["red"], COLOURS["green"]
        ff("-f", "lavfi", "-i", f"color=c=0x{r[0]:02x}{r[1]:02x}{r[2]:02x}:s=1920x1080:r=30:d=2",
           "-f", "lavfi", "-i", f"color=c=0x{g[0]:02x}{g[1]:02x}{g[2]:02x}:s=1920x1080:r=30:d=4",
           "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", "-pix_fmt", "yuv420p",
           str(run / "captures" / "turn.mp4"))
        im = json.loads(json.dumps(sm))
        im["shots"][1].update(asset="captures/turn.mp4", in_point=2.0)
        iout = R.render(im, run, run / "inpoint.mp4")
        check("a capture plays from its in-point", near(pixel(iout, 2.7), "green"), str(pixel(iout, 2.7)))

        sm["final"] = True
        try:
            R.check_final(sm, run)
            check("a short capture refuses under final", False, "accepted")
        except R.RenderError as e:
            check("a short capture refuses under final, naming it", "'sc'" in str(e), str(e))

    # captions are burned where the manifest places them, and nowhere for an `off` cue
    with tempfile.TemporaryDirectory() as d:
        run = Path(d)
        png(run / "flat.png", "blue")

        def cap_manifest(cues, final=True):   # final: no DRAFT mark in the bands these checks read
            return {"name": "c", "size": [1920, 1080], "fps": 30, "duration": 6.0, "final": final,
                    "sections": [{"id": "S", "start": 0.0, "end": 6.0, "voice": None, "voice_start": None}],
                    "shots": [{"id": "f", "section": "S", "kind": "card", "start": 0.0, "end": 6.0,
                               "asset": "flat.png"}],
                    "captions": cues}
        cues = [{"start": 1.0, "end": 3.0, "lines": ["Bottom caption here"], "placement": "bottom"},
                {"start": 3.5, "end": 5.5, "lines": ["Top caption here"], "placement": "top"}]
        out = R.render(cap_manifest(cues), run, run / "c.mp4")

        def white_box(video, t, x0, x1, y0, y1):
            raw = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video),
                                  "-frames:v", "1", "-vf", f"crop={x1 - x0}:{y1 - y0}:{x0}:{y0},format=gray",
                                  "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
            return sum(1 for b in raw if b > 220)

        def white(video, t, y0, y1):
            raw = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video),
                                  "-frames:v", "1", "-vf", f"crop=1920:{y1 - y0}:0:{y0},format=gray", "-f", "rawvideo",
                                  "-"], check=True, capture_output=True).stdout
            return sum(1 for b in raw if b > 220)
        check("a bottom cue draws in the bottom band and not the top",
              white(out, 2.0, 900, 1080) > 500 and white(out, 2.0, 0, 180) == 0,
              f"{white(out, 2.0, 900, 1080)} / {white(out, 2.0, 0, 180)}")
        check("a top cue draws in the top band and not the bottom",
              white(out, 4.5, 0, 180) > 500 and white(out, 4.5, 900, 1080) == 0,
              f"{white(out, 4.5, 0, 180)} / {white(out, 4.5, 900, 1080)}")
        check("no caption draws before the first cue",
              white(out, 0.5, 0, 180) == 0 and white(out, 0.5, 900, 1080) == 0)
        off = R.render(cap_manifest([{"start": 1.0, "end": 3.0, "lines": ["Hidden"], "placement": "off"}]), run,
                       run / "off.mp4")
        check("an off cue draws nothing", white(off, 2.0, 900, 1080) == 0 and white(off, 2.0, 0, 180) == 0)
        mixed = R.render(cap_manifest([{"start": 1.0, "end": 2.5, "lines": ["Shown"], "placement": "bottom"},
                                       {"start": 3.0, "end": 5.0, "lines": ["Hidden"], "placement": "off"}]),
                         run, run / "mixed.mp4")
        draft = R.render(cap_manifest([], final=False), run, run / "draft.mp4")
        corner = lambda v: white_box(v, 2.0, 0, 300, 0, 100)
        check("a draft carries a DRAFT mark in the top-left corner", corner(draft) > 200, str(corner(draft)))
        check("a final render carries no mark", corner(R.render(cap_manifest([], final=True), run,
                                                                run / "final.mp4")) == 0)
        check("beside a drawn cue, an off cue still draws nothing",
              white(mixed, 1.5, 900, 1080) > 0 and white(mixed, 4.0, 900, 1080) == 0,
              f"{white(mixed, 1.5, 900, 1080)} / {white(mixed, 4.0, 900, 1080)}")

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all nv_render checks passed")


if __name__ == "__main__":
    main()
