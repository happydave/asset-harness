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
     length; then the mix (nv_mix): voice, game and bed buses, ducked under the voice, normalised;
  4. the sections crossfaded at their boundaries, the manifest's captions burned in with libass, muxed
     with the voice, encoded once (h264 + aac).

A draft render allows slates and short captures (warned) and carries a DRAFT mark; `final=True` refuses
both. Segments and section files are cached under work/cache by a key over everything they depend on, so
a re-run renders only what changed; the final encode always runs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "music-video" / "prototypes"))
import render as MV  # noqa: E402  (importable only after the path line above)

import nv_captions as K  # noqa: E402
import nv_mix as NM  # noqa: E402

XFADE = MV.XFADE
RATE = 48000
FONT_DIR = "/usr/share/fonts/truetype/dejavu"
HASH_LIMIT = 64 * 1024 * 1024
CACHE_VERSION = 1       # bump when a segment or section recipe changes, so old cache files stop matching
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


def fingerprint(path: Path) -> str:
    """Identify a file's content: its sha256 up to HASH_LIMIT, size and mtime beyond (long captures)."""
    st = path.stat()
    if st.st_size > HASH_LIMIT:
        return f"{st.st_size}:{st.st_mtime_ns}"
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _key(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]


def _cached(target: Path, make, expect: float, what: str, fps: float) -> bool:
    """Make `target` through a temporary file unless it exists; a failed or short render is never cached.
    Returns True when the file was reused."""
    if target.exists():
        return True
    tmp = target.with_name(target.stem + ".part.mp4")
    make(tmp)
    MV._assert_duration(tmp, expect, what, fps=fps)
    os.replace(tmp, target)
    return False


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


def render(m: dict, run_dir: Path, out: Path, stats: dict | None = None) -> Path:
    """Render manifest `m` (paths relative to `run_dir`) to `out`. `stats`, if given, receives the counts of
    segments and sections made and reused."""
    validate(m)
    for w in check_final(m, run_dir):
        print(f"   warning: {w}")
    size, fps = tuple(m["size"]), m["fps"]
    work = run_dir / "work"
    cache = work / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    counts = {"segments_made": 0, "segments_reused": 0, "sections_made": 0, "sections_reused": 0}
    shots = m["shots"]
    last = len(shots) - 1
    seg_keys, seg_paths = {}, {}
    for i, s in enumerate(shots):
        dur = round(s["end"] - s["start"] + (XFADE if i < last else 0.0), 6)
        asset = run_dir / s["asset"]
        entry = {k: v for k, v in s.items() if k not in ("start", "end")}
        key = _key({"v": CACHE_VERSION, "entry": entry, "dur": dur, "asset": fingerprint(asset), "size": size,
                    "fps": fps})
        seg = cache / f"seg_{key}.mp4"

        def make(tmp, s=s, asset=asset, dur=dur):
            if s["kind"] in ("still", "kenburns"):
                MV._render_still_segment(asset, s.get("kb", {"zoom": "in", "pan": "c"}), dur, tmp, size=size, fps=fps)
            elif s["kind"] in ("card", "slate"):
                _static_segment(asset, dur, tmp, size, fps)
            elif s["kind"] == "capture":
                _capture_segment(asset, s.get("in_point", 0.0), dur, tmp, size, fps)
            else:
                raise RenderError(f"shot {s['id']!r}: unknown kind {s['kind']!r}")
        reused = _cached(seg, make, dur, f"shot {s['id']} segment ({s['kind']})", fps)
        counts["segments_reused" if reused else "segments_made"] += 1
        seg_keys[s["id"]], seg_paths[s["id"]] = key, seg

    sec_files, sec_bounds = [], []
    for k, sec in enumerate(m["sections"]):
        own = [s for s in shots if s["section"] == sec["id"]]
        bounds = [round(s["start"] - sec["start"], 6) for s in own]
        length = round(sec["end"] - sec["start"] + (XFADE if k < len(m["sections"]) - 1 else 0.0), 6)
        key = _key({"v": CACHE_VERSION, "segs": [seg_keys[s["id"]] for s in own], "bounds": bounds,
                    "length": length})
        f = cache / f"section_{key}.mp4"

        def make(tmp, own=own, bounds=bounds, length=length):
            args, graph, label = _chain([seg_paths[s["id"]] for s in own], bounds)
            cmd = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *args]
            cmd += (["-filter_complex", graph, "-map", label] if graph else ["-map", "0:v"])
            _run(cmd + ["-t", f"{length:.3f}", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(tmp)])
        reused = _cached(f, make, length, f"section {sec['id']}", fps)
        counts["sections_reused" if reused else "sections_made"] += 1
        sec_files.append(f)
        sec_bounds.append(sec["start"])

    voice_track(m, run_dir, work / "voice.wav")
    report = NM.mix({**m, "mix": m.get("mix", NM.MIX_DEFAULTS)}, run_dir, work / "mix.wav")
    args, graph, label = _chain(sec_files, sec_bounds)
    cues = m.get("captions", [])
    draft = not m.get("final")
    ass = work / "captions.ass"
    if K.drawable(cues) or draft:
        ass.write_text(K.ass(cues, draft_mark_until=m["duration"] if draft else None))
        burn = f"subtitles=filename={_filter_path(ass)}:fontsdir={_filter_path(Path(FONT_DIR))}"
        graph = (graph + ";" if graph else "") + f"{label if graph else '[0:v]'}{burn}[burned]"
        label = "[burned]"
    cmd = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *args, "-i", str(work / "mix.wav")]
    cmd += (["-filter_complex", graph, "-map", label] if graph else ["-map", "0:v"])
    cmd += ["-map", f"{len(sec_files)}:a", "-t", f"{m['duration']:.3f}", "-c:v", "libx264", "-crf", "20",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    _run(cmd)
    MV._assert_duration(out, m["duration"], "output video stream", tol=3.0 / fps, video_stream=True, fps=fps)
    if stats is not None:
        stats.update(counts, loudness_i=report.get("output", {}).get("i"),
                     true_peak=report.get("output", {}).get("tp"), ducking_db=report.get("ducking_db"))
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
