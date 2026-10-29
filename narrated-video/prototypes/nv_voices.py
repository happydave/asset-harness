#!/usr/bin/env python3
"""Voices: turn a section's spoken paragraphs into one normalised take.

Every backend returns the same thing — the take (mono 48 kHz 16-bit WAV at -18 LUFS), the start of each
paragraph within it, and a recipe that says how it was made — so the stages after this one cannot tell
which voice produced it.

  kokoro-local    Kokoro-82M on the workstation CPU, in narrated-video/.venv (setup_kokoro.sh), with
                  HF_HOME pointed at narrated-video/models so the weights stay in the track.
  owner-recorded  the owner's recording of the whole section at <run>/recordings/<section-id>.<ext>,
                  taken in as one paragraph.

The take's duration is what layout times the section by.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

import nv_script as S

HERE = Path(__file__).resolve().parent
TRACK = HERE.parent
KOKORO_PY = TRACK / ".venv" / "bin" / "python"
MODELS = TRACK / "models"
RATE = 48000
LUFS = -18.0
PARA_GAP = 0.35
DUR_TOL = 1.0 / 30


class VoiceError(RuntimeError):
    """A take could not be made. Raised before layout, naming what is missing."""


def _probe_duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                          "default=nk=1:nw=1", str(path)], capture_output=True, text=True)
    if out.returncode or not out.stdout.strip():
        raise VoiceError(f"ffprobe cannot read {path}: {out.stderr.strip()[:200]}")
    return float(out.stdout.strip())


def measure_lufs(path: Path) -> float:
    """Integrated loudness of a file, from loudnorm's analysis pass."""
    out = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-af",
                          "loudnorm=print_format=json", "-f", "null", "-"], capture_output=True, text=True)
    blob = out.stderr[out.stderr.rindex("{"):out.stderr.rindex("}") + 1]
    return float(json.loads(blob)["input_i"])


def normalise(inputs: list[Path], out: Path) -> list[float]:
    """Join `inputs` with PARA_GAP of silence between them into one mono 48 kHz take at LUFS.
    Returns each input's start offset in the take."""
    durs = [_probe_duration(p) for p in inputs]
    offsets, t = [], 0.0
    for d in durs:
        offsets.append(round(t, 4))
        t += d + PARA_GAP
    expected = sum(durs) + PARA_GAP * (len(durs) - 1)
    chains = []
    for i in range(len(inputs)):
        pad = f",apad=pad_dur={PARA_GAP}" if i < len(inputs) - 1 else ""
        chains.append(f"[{i}:a]aresample={RATE},aformat=channel_layouts=mono{pad}[a{i}]")
    graph = (";".join(chains) + ";" + "".join(f"[a{i}]" for i in range(len(inputs)))
             + f"concat=n={len(inputs)}:v=0:a=1,loudnorm=I={LUFS}:TP=-1.5:LRA=11,aresample={RATE}[out]")
    cmd = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error"]
    for p in inputs:
        cmd += ["-i", str(p)]
    cmd += ["-filter_complex", graph, "-map", "[out]", "-c:a", "pcm_s16le", "-ar", str(RATE), "-ac", "1",
            str(out)]
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(cmd, check=True)
    got = _probe_duration(out)
    if abs(got - expected) > DUR_TOL:
        raise VoiceError(f"take {out} is {got:.3f}s, expected {expected:.3f}s from its paragraphs")
    return offsets


def _kokoro(sec: S.Section, voice: dict, run_dir: Path) -> tuple[list[Path], dict]:
    if not KOKORO_PY.exists():
        raise VoiceError(f"kokoro-local needs {KOKORO_PY}; build it with {TRACK / 'setup_kokoro.sh'}")
    with tempfile.TemporaryDirectory(dir=run_dir) as d:
        req = Path(d) / "request.json"
        paras = Path(d) / "paras"
        req.write_text(json.dumps({"paragraphs": sec.text.paragraphs, "voice": voice["voice"],
                                   "seed": voice["seed"], "speed": voice["speed"], "out_dir": str(paras)}))
        env = {**os.environ, "HF_HOME": str(MODELS)}
        res = subprocess.run([str(KOKORO_PY), str(HERE / "kokoro_worker.py"), str(req)],
                             capture_output=True, text=True, env=env)
        if res.returncode:
            raise VoiceError(f"kokoro_worker failed for section {sec.id!r}: {res.stderr.strip()[-600:]}")
        result = json.loads(res.stdout.strip().splitlines()[-1])
        keep = run_dir / "narration" / f"{sec.id}.paras"
        keep.mkdir(parents=True, exist_ok=True)
        files = []
        for f in result.pop("files"):
            dst = keep / Path(f).name
            Path(f).replace(dst)
            files.append(dst)
    recipe = {"backend": "kokoro-local", "voice": voice["voice"], "seed": voice["seed"],
              "speed": voice["speed"], **result}
    return files, recipe


def _recording(sec: S.Section, run_dir: Path) -> tuple[list[Path], dict]:
    rec_dir = run_dir / "recordings"
    found = sorted(p for p in rec_dir.glob(f"{sec.id}.*") if p.is_file()) if rec_dir.is_dir() else []
    if not found:
        raise VoiceError(f"owner-recorded: no recording for section {sec.id!r}; "
                         f"expected {rec_dir / (sec.id + '.<wav|flac|m4a|…>')}")
    src = found[0]
    return [src], {"backend": "owner-recorded", "source": src.name,
                   "sha256": hashlib.sha256(src.read_bytes()).hexdigest()}


def take(sec: S.Section, voice: dict, run_dir: Path) -> dict:
    """Make section `sec`'s take under `run_dir`/narration and return its record."""
    if sec.silent:
        raise VoiceError(f"section {sec.id!r} is silent and has no take")
    run_dir.mkdir(parents=True, exist_ok=True)
    if voice["backend"] == "kokoro-local":
        inputs, recipe = _kokoro(sec, voice, run_dir)
    elif voice["backend"] == "owner-recorded":
        inputs, recipe = _recording(sec, run_dir)
    else:
        raise VoiceError(f"unknown backend {voice['backend']!r}")
    out = run_dir / "narration" / f"{sec.id}.wav"
    offsets = normalise(inputs, out)
    record = {"section": sec.id, "path": str(out.relative_to(run_dir)), "duration": _probe_duration(out),
              "paragraph_offsets": offsets, "recipe": recipe}
    (run_dir / "narration" / f"{sec.id}.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def paragraphs_for(sec: S.Section, record: dict) -> list[str]:
    """The spoken text per aligned span: one per paragraph, or the whole section for a single recording."""
    if len(record["paragraph_offsets"]) == 1 and len(sec.text.paragraphs) > 1:
        return [" ".join(sec.text.paragraphs)]
    return sec.text.paragraphs

