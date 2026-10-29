#!/usr/bin/env python3
"""Regression checks for render.py's duration guards. Plain `python3 test_render.py`, no pytest.

Same convention as test_timeline.py / test_manifest.py: exits non-zero on failure. Needs ffmpeg on PATH
(the renderer's only dependency). Renders one tiny solid-colour segment, so it is cheap.

The guard under test is the WI 1034 hardening: a per-segment duration mismatch must raise RenderError
before assembly, instead of silently collapsing the xfade chain (the WI 1004 B-1 failure mode).
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import manifest as M
import render as R

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILS.append(name)


def raises(name, fn, exc=R.RenderError):
    try:
        fn()
    except exc:
        print(f"  ok   {name}")
        return
    except Exception as e:
        print(f"  FAIL {name} (raised {type(e).__name__}: {e})")
        FAILS.append(name)
        return
    print(f"  FAIL {name} (no exception)")
    FAILS.append(name)


def _solid_png(path: Path, colour="steelblue"):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"color=c={colour}:s=1280x720", "-frames:v", "1", str(path)], check=True)


def _stream(path: Path) -> dict:
    """The first video stream's size, rate and packet count."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
         "stream=width,height,r_frame_rate,nb_read_packets", "-of", "json", str(path)],
        check=True, capture_output=True, text=True)
    return json.loads(out.stdout)["streams"][0]


def _gray_frames(path: Path, w: int = 32, h: int = 18) -> list[bytes]:
    """Every decoded frame, shrunk to w x h grey, so frames compare by picture rather than by codec noise."""
    raw = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path),
                          "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                         check=True, capture_output=True).stdout
    n = w * h
    return [raw[i:i + n] for i in range(0, len(raw), n)]


def _mean_abs_diff(a: bytes, b: bytes) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def _sine_flac(path: Path, seconds: float):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"sine=frequency=220:sample_rate=44100:duration={seconds}",
                    str(path)], check=True)


def _tiny_manifest(tmp: Path, duration: float, loop=None):
    """Two shots over a short sine, with real assets on disk."""
    _solid_png(tmp / "s0.png", "steelblue")
    _solid_png(tmp / "s1.png", "seagreen")
    _sine_flac(tmp / "song.flac", duration)
    half = round(duration / 2, 3)
    shots = [
        M.Shot(index=0, section="verse", lines=[], t_start=0.0, t_end=half, kind="kenburns",
               prompt="p0", asset="s0.png"),
        M.Shot(index=1, section="verse", lines=[], t_start=half, t_end=duration, kind="kenburns",
               prompt="p1", asset="s1.png"),
    ]
    return M.Manifest(audio="song.flac", duration=duration, source_timeline="t.json", shots=shots,
                      loop=loop)


def main():
    if not subprocess.run(["which", "ffmpeg"], capture_output=True).returncode == 0:
        print("SKIP: ffmpeg not on PATH")
        return

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        img = tmp / "solid.png"
        _solid_png(img)
        seg = tmp / "seg.mp4"
        target = 2.0
        R._render_still_segment(img, {"zoom": "in", "pan": "c"}, target, seg)

        # the segment renders to its target length (this is what B-1 broke: it came out ~0.83x short)
        measured = R._probe_duration(seg)
        check("still segment renders to target duration",
              abs(measured - target) <= R.DUR_TOL, f"target {target} got {measured}")

        # video-stream duration helper agrees (frames / FPS)
        vdur = R._probe_video_duration(seg)
        check("video-stream duration matches", abs(vdur - target) <= R.DUR_TOL, f"got {vdur}")
        st = _stream(seg)
        check("a segment rendered without a size or rate is 1280x720 at 30 fps",
              (st["width"], st["height"], st["r_frame_rate"]) == (1280, 720, "30/1"), str(st))

        # the guard PASSES on a correct segment ...
        try:
            R._assert_duration(seg, target, "correct segment")
            print("  ok   guard passes on a correct segment")
        except R.RenderError as e:
            print(f"  FAIL guard passes on a correct segment ({e})")
            FAILS.append("guard passes on a correct segment")

        # ... and FIRES when the segment is not the asked-for length. A ~0.83x short segment is exactly
        # the B-1 shape; assert against a longer expected to simulate "segment came out short".
        raises("guard rejects a short segment",
               lambda: R._assert_duration(seg, target / 0.83, "short segment"))
        raises("guard rejects a long segment",
               lambda: R._assert_duration(seg, target * 1.5, "long segment"))

        # a mismatch within tolerance (sub-2-frame) must NOT fire (no false positive on quantisation)
        try:
            R._assert_duration(seg, target + (1.0 / R.FPS), "within-tolerance")
            print("  ok   guard tolerates sub-frame quantisation")
        except R.RenderError as e:
            print(f"  FAIL guard tolerates sub-frame quantisation ({e})")
            FAILS.append("guard tolerates sub-frame quantisation")

    # --- the loop block emits a SECOND artifact and leaves the first alone (WI 1159) ---
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        dur = 4.0
        plain = _tiny_manifest(tmp, dur)
        R.render(plain, tmp, tmp / "plain.mp4", tmp / "work_plain")
        looped = _tiny_manifest(tmp, dur, loop=M.Loop(length=3.0, crossfade=0.3))
        R.render(looped, tmp, tmp / "cut.mp4", tmp / "work_loop")

        loop_out = tmp / "cut_loop.mp4"
        check("the loop cut is written alongside the full cut", loop_out.is_file())
        check("the loop report is written next to it", (tmp / "cut_loop.loop.json").is_file())
        check("the full cut is unchanged by the loop block",
              abs(R._probe_video_duration(tmp / "cut.mp4")
                  - R._probe_video_duration(tmp / "plain.mp4")) < 1e-6,
              f"{R._probe_video_duration(tmp / 'cut.mp4')} vs "
              f"{R._probe_video_duration(tmp / 'plain.mp4')}")
        check("the full cut still reaches the song duration",
              abs(R._probe_video_duration(tmp / "cut.mp4") - dur) <= 3.0 / R.FPS)
        check("the loop cut is the loop length, not the full length",
              abs(R._probe_video_duration(loop_out) - 3.0) <= 1.0 / R.FPS,
              str(R._probe_video_duration(loop_out)))
        rep = json.loads((tmp / "cut_loop.loop.json").read_text())
        check("the report records where the dissolve was placed",
              rep["blend_at"] == "end", str(rep.get("blend_at")))
        check("a loop point clear of the shot dissolves carries no note",
              rep["shot_boundary_note"] is None, str(rep["shot_boundary_note"]))

        # ... and one that lands ON the shot boundary does carry it.
        on_seam = _tiny_manifest(tmp, dur, loop=M.Loop(length=2.0, crossfade=0.3))
        R.render(on_seam, tmp, tmp / "seam.mp4", tmp / "work_seam")
        rep2 = json.loads((tmp / "seam_loop.loop.json").read_text())
        check("a loop point inside a shot dissolve is flagged in the report",
              rep2["shot_boundary_note"] is not None and "2.0s" in rep2["shot_boundary_note"],
              str(rep2["shot_boundary_note"]))

    # --- the candidate layer (WI 1175) is invisible to the renderer ---
    # Same manifest with and without a full candidate layer must produce identical decoded frames
    # (framemd5 -- codec bytes are encoder-dependent; decoded frames are the deterministic form of
    # "byte-identical behavior").
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        dur = 4.0
        plain = _tiny_manifest(tmp, dur)
        R.render(plain, tmp, tmp / "plain.mp4", tmp / "work_plain")
        layered = _tiny_manifest(tmp, dur)
        for s in layered.shots:
            s.candidates = [
                M.Candidate(asset=s.asset, verdict="chosen", recipe={"seed": s.index},
                            provenance={"prompt": s.prompt, "lines": s.lines}),
                M.Candidate(asset=f"unused{s.index}.png", verdict="culled", culled_by="gate"),
            ]
            s.pick = M.Pick(picked_by="machine-provisional")
        layered.song_candidates = [M.Candidate(asset="song.flac", verdict="chosen")]
        layered.song_pick = M.Pick(picked_by="machine-auto")
        layered.scorer_versions = {"pickscore": "v2"}
        R.render(layered, tmp, tmp / "layered.mp4", tmp / "work_layered")

        def framemd5(p):
            out = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(p),
                                  "-f", "framemd5", "-"], check=True, capture_output=True,
                                 text=True)
            return [ln for ln in out.stdout.splitlines() if not ln.startswith("#")]

        check("candidate layer renders to identical decoded frames",
              framemd5(tmp / "plain.mp4") == framemd5(tmp / "layered.mp4"))

    # --- the shot primitives render at a caller's frame size and rate (WI 2510) ---
    # 60 fps, not the default 30, so a primitive that ignored the rate would come out different.
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        size, fps, target = (1920, 1080), 60, 2.0
        img = tmp / "solid.png"
        _solid_png(img)
        seg = tmp / "seg1080.mp4"
        R._render_still_segment(img, {"zoom": "in", "pan": "l"}, target, seg, size=size, fps=fps)
        st = _stream(seg)
        check("1080p still segment is 1920x1080", (st["width"], st["height"]) == size, str(st))
        check("1080p still segment is at 60 fps", st["r_frame_rate"] == "60/1", st["r_frame_rate"])
        check("1080p still segment has seg_dur*fps frames", int(st["nb_read_packets"]) == 120,
              st["nb_read_packets"])
        check("video-stream duration counts frames at the given rate",
              abs(R._probe_video_duration(seg, fps=fps) - target) <= 2.0 / fps,
              str(R._probe_video_duration(seg, fps=fps)))

        clip = tmp / "clip.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi",
                        "-i", "testsrc=s=832x480:r=16:d=1.5", "-pix_fmt", "yuv420p", str(clip)],
                       check=True)
        vseg = tmp / "clip1080.mp4"
        R._render_video_segment(clip, target, vseg, size=size, fps=fps)
        st = _stream(vseg)
        check("1080p clip segment is 1920x1080 at 60 fps, held to the window",
              (st["width"], st["height"], st["r_frame_rate"], int(st["nb_read_packets"]))
              == (1920, 1080, "60/1", 120), str(st))

        # the tolerance is two frames at the given rate: 1.5 frames off passes, 3 frames off fails
        # (3 frames at 60 fps is inside the 30 fps default's two frames, so this needs the rate)
        try:
            R._assert_duration(seg, target + 1.5 / fps, "1.5 frames off", fps=fps)
            print("  ok   guard tolerates 1.5 frames at 60 fps")
        except R.RenderError as e:
            print(f"  FAIL guard tolerates 1.5 frames at 60 fps ({e})")
            FAILS.append("guard tolerates 1.5 frames at 60 fps")
        raises("guard rejects 3 frames off at 60 fps",
               lambda: R._assert_duration(seg, target + 3.0 / fps, "3 frames off", fps=fps))
        try:
            R._assert_duration(seg, target, "video stream at 60 fps", video_stream=True, fps=fps)
            print("  ok   video-stream guard measures at the given rate")
        except R.RenderError as e:
            print(f"  FAIL video-stream guard measures at the given rate ({e})")
            FAILS.append("video-stream guard measures at the given rate")

        # the move spans the whole segment at the given rate: a zoom timed at 30 fps inside a 60 fps
        # segment reaches its end halfway, leaving the second half frozen
        textured = tmp / "textured.png"
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi",
                        "-i", "testsrc2=s=1280x720", "-frames:v", "1", str(textured)], check=True)
        zseg = tmp / "zoom1080.mp4"
        R._render_still_segment(textured, {"zoom": "in", "pan": "c"}, target, zseg, size=size, fps=fps)
        frames = _gray_frames(zseg)
        # a moving zoom differs by several grey levels between these frames; a frozen one by under 0.1
        late = _mean_abs_diff(frames[60], frames[119])
        check("the Ken Burns move is still moving in the second half of a 60 fps segment",
              len(frames) == 120 and late > 1.0, f"{len(frames)} frames, diff {late:.3f}")

        # a 60 fps source keeps every frame at 60 fps: each frame of this one is a different level,
        # so a clip resampled through a lower rate shows as pairs of identical frames
        src60 = tmp / "steps60.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi",
                        "-i", "nullsrc=s=320x180:r=60:d=1.5,geq=lum='16+mod(N*40\\,200)':cb=128:cr=128",
                        "-pix_fmt", "yuv420p", str(src60)], check=True)
        cseg = tmp / "steps1080.mp4"
        R._render_video_segment(src60, target, cseg, size=size, fps=fps)
        frames = _gray_frames(cseg)
        repeats = sum(_mean_abs_diff(frames[i], frames[i + 1]) < 5 for i in range(89))
        check("a 60 fps clip keeps every source frame at 60 fps", repeats == 0,
              f"{repeats} repeated frames in the first 90")

    vf_default = R._kenburns_vf({"zoom": "in", "pan": "c"}, 2.0)
    vf_1080 = R._kenburns_vf({"zoom": "in", "pan": "c"}, 2.0, size=(1920, 1080), fps=60)
    check("default Ken Burns pre-upscale is 6400 px", vf_default.startswith("scale=6400:-2,"), vf_default)
    check("default Ken Burns zoompan is 1280x720 at 30 fps", ":s=1280x720:fps=30," in vf_default, vf_default)
    check("1080p Ken Burns pre-upscale scales with the width", vf_1080.startswith("scale=9600:-2,"), vf_1080)
    check("1080p Ken Burns zoompan targets the size and rate",
          ":s=1920x1080:fps=60," in vf_1080, vf_1080)

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all render-guard checks passed")


if __name__ == "__main__":
    main()
