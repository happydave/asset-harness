#!/usr/bin/env python3
"""Render a narrated-video manifest to an mp4: a pure function of the manifest and the files it names.

No timing is decided here. Every start, end and voice placement comes from the manifest (`nv_layout.py`).
Stills and Ken Burns shots go through the music-video track's shot functions at this track's size and
rate. Cards and slates are their images, shown whole. A capture plays from its in-point, fitted inside
the frame without cropping (a game's HUD sits at the edges), and holds its last frame if it runs out.

Pipeline, ffmpeg on the workstation:
  1. each shot -> a 1920x1080 30 fps segment; every segment but the video's last carries XFADE more, so
     the dissolve into the next shot begins exactly at the boundary;
  2. each section's segments -> one section file, crossfaded at the shot boundaries;
  3. the voice track: each section's take placed at its voice start in silence, exactly the video's
     length;
  4. the sections crossfaded at their boundaries, the manifest's captions burned in with libass, muxed
     with the voice, encoded once (h264 + aac).

A draft render allows slates and short captures (warned); `final=True` refuses both.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "music-video" / "prototypes"))
import render as MV  # noqa: E402  (importable only after the path line above)

import nv_captions as K  # noqa: E402

XFADE = MV.XFADE
RATE = 48000
FONT_DIR = "/usr/share/fonts/truetype/dejavu"
EPS = 1e-6


class RenderError(RuntimeError):
    """The manifest or a rendered artifact is not what the render needs. Raised before the next stage."""


def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def validate(m: dict) -> None:
    """Refuse a manifest whose shots or sections do not partition its duration."""
    for key in ("shots", "sections"):
        items = m[key]
        if not items:
            raise RenderError(f"manifest has no {key}")
        if abs(items[0]["start"]) > EPS:
            raise RenderError(f"{key}: the first starts at {items[0]['start']}, not 0")
        for a, b in zip(items, items[1:]):
            if abs(a["end"] - b["start"]) > EPS:
                raise RenderError(f"{key}: {a['id']!r} ends at {a['end']} but {b['id']!r} starts at {b['start']} "
                                  f"({'gap' if b['start'] > a['end'] else 'overlap'})")
        for it in items:
            if not (0 <= it["start"] < it["end"] <= m["duration"] + EPS):
                raise RenderError(f"{key}: {it['id']!r} spans {it['start']}..{it['end']}, outside 0..{m['duration']}")
        if abs(items[-1]["end"] - m["duration"]) > EPS:
            raise RenderError(f"{key}: the last ends at {items[-1]['end']}, not the duration {m['duration']}")


def _static_segment(img: Path, dur: float, out: Path, size, fps) -> None:
    w, h = size
    _run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-framerate", str(fps), "-loop", "1", "-t", f"{dur:.3f}",
          "-i", str(img), "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1", "-r", str(fps),
          "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(out)])


def _capture_segment(clip: Path, in_point: float, dur: float, out: Path, size, fps) -> None:
    w, h = size
    avail = MV._probe_duration(clip) - in_point
    pad = max(0.0, dur - avail)
    _run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-ss", f"{in_point:.3f}", "-i", str(clip), "-an",
          "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,"
          f"setsar=1,fps={fps},tpad=stop_mode=clone:stop_duration={pad:.3f}",
          "-t", f"{dur:.3f}", "-r", str(fps), "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(out)])


def _chain(inputs: list[Path], boundaries: list[float]) -> tuple[list[str], str, str]:
    """ffmpeg inputs and an xfade filtergraph joining `inputs` with each dissolve starting at its boundary."""
    args = [a for p in inputs for a in ("-i", str(p))]
    steps, prev = [], "[0:v]"
    for i in range(1, len(inputs)):
        steps.append(f"{prev}[{i}:v]xfade=transition=fade:duration={XFADE}:offset={boundaries[i]:.3f}[v{i}]")
        prev = f"[v{i}]"
    return args, ";".join(steps), prev


def _filter_path(path: Path) -> str:
    """A path as an ffmpeg filter option value: quoted, with the quote and backslash escaped."""
    return "'" + str(path).replace("\\", "\\\\").replace("'", "'\\''") + "'"


def check_final(m: dict, run_dir: Path) -> list[str]:
    """What a final render refuses: slates, and captures shorter than their slots. Returns draft warnings."""
    warnings, refusals = [], []
    for s in m["shots"]:
        slot = s["end"] - s["start"]
        if s["kind"] == "slate":
            refusals.append(f"shot {s['id']!r} is a slate: record captures/{s['id']}.mp4")
        elif s["kind"] == "capture":
            avail = MV._probe_duration(run_dir / s["asset"]) - s.get("in_point", 0.0)
            if avail < slot - 1.0 / m["fps"]:
                msg = (f"shot {s['id']!r}: capture has {avail:.2f}s after its in-point for a {slot:.2f}s slot; "
                       f"its last frame holds")
                (refusals if m.get("final") else warnings).append(msg)
    if m.get("final") and refusals:
        raise RenderError("a final render refuses: " + "; ".join(refusals))
    return warnings


def voice_track(m: dict, run_dir: Path, out: Path) -> Path:
    """Silence the video's length, with each section's take written in at its voice start."""
    total = round(m["duration"] * RATE)
    pcm = bytearray(total * 2)
    for sec in m["sections"]:
        if not sec.get("voice"):
            continue
        with wave.open(str(run_dir / sec["voice"]), "rb") as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, RATE):
                raise RenderError(f"take {sec['voice']} is not mono 16-bit {RATE} Hz")
            frames = w.readframes(w.getnframes())
        at = round(sec["voice_start"] * RATE) * 2
        if at + len(frames) > round(sec["end"] * RATE) * 2:
            raise RenderError(f"section {sec['id']!r}: its take runs past the section's end")
        pcm[at:at + len(frames)] = frames
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(pcm))
    return out


def render(m: dict, run_dir: Path, out: Path) -> Path:
    """Render manifest `m` (paths relative to `run_dir`) to `out`."""
    validate(m)
    for w in check_final(m, run_dir):
        print(f"   warning: {w}")
    size, fps = tuple(m["size"]), m["fps"]
    work = run_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    shots = m["shots"]
    last = len(shots) - 1
    seg_paths = {}
    for i, s in enumerate(shots):
        dur = s["end"] - s["start"] + (XFADE if i < last else 0.0)
        seg = work / f"seg_{i:03d}_{s['id']}.mp4"
        asset = run_dir / s["asset"]
        if s["kind"] in ("still", "kenburns"):
            MV._render_still_segment(asset, s.get("kb", {"zoom": "in", "pan": "c"}), dur, seg, size=size, fps=fps)
        elif s["kind"] in ("card", "slate"):
            _static_segment(asset, dur, seg, size, fps)
        elif s["kind"] == "capture":
            _capture_segment(asset, s.get("in_point", 0.0), dur, seg, size, fps)
        else:
            raise RenderError(f"shot {s['id']!r}: unknown kind {s['kind']!r}")
        MV._assert_duration(seg, dur, f"shot {s['id']} segment ({s['kind']})", fps=fps)
        seg_paths[s["id"]] = seg

    sec_files, sec_bounds = [], []
    for k, sec in enumerate(m["sections"]):
        own = [s for s in shots if s["section"] == sec["id"]]
        bounds = [s["start"] - sec["start"] for s in own]
        length = sec["end"] - sec["start"] + (XFADE if k < len(m["sections"]) - 1 else 0.0)
        f = work / f"section_{k:02d}_{sec['id']}.mp4"
        args, graph, label = _chain([seg_paths[s["id"]] for s in own], bounds)
        cmd = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *args]
        cmd += (["-filter_complex", graph, "-map", label] if graph else ["-map", "0:v"])
        _run(cmd + ["-t", f"{length:.3f}", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(f)])
        MV._assert_duration(f, length, f"section {sec['id']}", fps=fps)
        sec_files.append(f)
        sec_bounds.append(sec["start"])

    voice = voice_track(m, run_dir, work / "voice.wav")
    args, graph, label = _chain(sec_files, sec_bounds)
    cues = m.get("captions", [])
    if K.drawable(cues):
        ass = work / "captions.ass"
        ass.write_text(K.ass(cues))
        burn = f"subtitles=filename={_filter_path(ass)}:fontsdir={_filter_path(Path(FONT_DIR))}"
        graph = (graph + ";" if graph else "") + f"{label if graph else '[0:v]'}{burn}[burned]"
        label = "[burned]"
    cmd = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *args, "-i", str(voice)]
    cmd += (["-filter_complex", graph, "-map", label] if graph else ["-map", "0:v"])
    cmd += ["-map", f"{len(sec_files)}:a", "-t", f"{m['duration']:.3f}", "-c:v", "libx264", "-crf", "20",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    _run(cmd)
    MV._assert_duration(out, m["duration"], "output video stream", tol=3.0 / fps, video_stream=True, fps=fps)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("manifest")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    mp = Path(args.manifest).resolve()
    render(json.loads(mp.read_text()), mp.parent, Path(args.out))


if __name__ == "__main__":
    main()
