#!/usr/bin/env python3
"""The mix: voice, game and bed buses, the game and bed ducked under the voice, one loudness target.

Bed cues are laid out here for layout to store. Consecutive sections naming the same bed form one cue,
whose instrumental bed is generated once per key (tags, bpm, key, seed, length, checkpoint) by the
driver's bed stage. The mix itself reads only the manifest and files on disk:

  voice  the voice track, at `voice_db`
  game   each capture's own audio, from its in-point for its slot, faded, at its `game_db`
  bed    each cue's file, crossfade-looped when short, trimmed and faded to its span, at its gain

The game and bed buses pass through sidechaincompress keyed by the voice. The sum is normalised in two
passes toward the target (loudnorm, linear) and measured again. `work/mix.json` reports what was measured,
what was applied, and how far the bed ducked under speech; a result off target is refused with that
evidence.
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import subprocess
from pathlib import Path

MIX_DEFAULTS = {"target_lufs": -16.0, "true_peak": -1.0, "voice_db": 0.0}
GEN_PAD = 2
GEN_MAX = 180
CHECKPOINT = "turbo"
RATE = 48000
GAME_FADE = 0.25
BED_FADE_IN, BED_FADE_OUT, BED_LOOP_XFADE = 1.5, 2.0, 2.0
DUCK = {"threshold": 0.015, "ratio": 8, "attack": 15, "release": 350}
WINDOW = 0.1
ACTIVE_DBFS = -40.0
LUFS_TOL, TP_ALLOWANCE = 1.0, 0.5


class MixError(RuntimeError):
    """The mix is not what the manifest asked for. Raised with the measurements behind the verdict."""


def gen_length(span: float) -> int:
    """Seconds to generate for a cue: its span plus a margin, capped; a longer span loops."""
    return min(math.ceil(span - 1e-9) + GEN_PAD, GEN_MAX)


def bed_key(spec: dict, length: int) -> str:
    keyed = {k: spec[k] for k in ("tags", "bpm", "key", "seed")}
    blob = json.dumps({**keyed, "length": length, "checkpoint": CHECKPOINT}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def build_cues(beds: dict[str, dict], sections: list[dict], named: dict[str, str | None]) -> list[dict]:
    """Bed cues from the laid-out sections. `named` maps section id -> bed id (or None)."""
    cues, run = [], None
    for sec in sections:
        bid = named.get(sec["id"])
        if run and run["bed"] == bid:
            run["end"] = sec["end"]
            continue
        if run:
            cues.append(run)
        run = {"bed": bid, "start": sec["start"], "end": sec["end"]} if bid else None
    if run:
        cues.append(run)
    out = []
    for i, c in enumerate(cues):
        spec = beds[c["bed"]]
        span = round(c["end"] - c["start"], 3)
        length = gen_length(span)
        key = bed_key(spec, length)
        out.append({"id": f"cue{i}", "bed": c["bed"], "start": c["start"], "end": c["end"], "span": span,
                    "gen_length": length, "key": key, "asset": f"beds/{key}.flac", "gain_db": spec["gain_db"],
                    "spec": {k: spec[k] for k in ("tags", "bpm", "key", "seed")}})
    return out


def _probe(path: Path, entries: str, stream: str | None = None) -> str:
    cmd = ["ffprobe", "-v", "error"] + (["-select_streams", stream] if stream else [])
    cmd += ["-show_entries", entries, "-of", "default=nk=1:nw=1", str(path)]
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def has_audio(path: Path) -> bool:
    return bool(_probe(path, "stream=codec_type", "a:0"))


def _duration(path: Path) -> float:
    return float(_probe(path, "format=duration"))


def _loudnorm(path: Path, af: str) -> dict:
    out = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-af", af, "-f", "null", "-"],
                         capture_output=True, text=True)
    blob = out.stderr[out.stderr.rindex("{"):out.stderr.rindex("}") + 1]
    return json.loads(blob)


def measure(path: Path, target: float, tp: float) -> dict:
    return _loudnorm(path, f"loudnorm=I={target}:TP={tp}:LRA=11:print_format=json")


def _graph(m: dict, run_dir: Path) -> tuple[list[str], str]:
    """ffmpeg inputs and filtergraph producing [pre] (the summed pre-mix) and [bedstem] (the ducked bed)."""
    dur, mix = m["duration"], m["mix"]
    inputs = ["-i", str(run_dir / "work" / "voice.wav")]
    steps = [f"[0:a]aformat=sample_rates={RATE}:channel_layouts=stereo,volume={mix['voice_db']}dB,"
             f"asplit=3[v][vk1][vk2]"]
    n = 1
    games = []
    for s in m["shots"]:
        if s["kind"] != "capture" or not has_audio(run_dir / s["asset"]):
            continue
        slot = s["end"] - s["start"]
        inputs += ["-i", str(run_dir / s["asset"])]
        steps.append(f"[{n}:a]atrim=start={s.get('in_point', 0.0):.3f}:duration={slot:.3f},asetpts=PTS-STARTPTS,"
                     f"aformat=sample_rates={RATE}:channel_layouts=stereo,afade=t=in:d={GAME_FADE},"
                     f"afade=t=out:st={max(0.0, slot - GAME_FADE):.3f}:d={GAME_FADE},"
                     f"volume={s.get('game_db', -14.0)}dB,adelay={round(s['start'] * 1000)}:all=1[g{len(games)}]")
        games.append(f"[g{len(games)}]")
        n += 1
    beds = []
    for c in m.get("beds", []):
        path = run_dir / c["asset"]
        if not path.exists():
            raise MixError(f"bed file {path} is missing; the driver's bed stage makes it")
        length = _duration(path)
        if length < c["span"] and length <= 2 * BED_LOOP_XFADE:
            raise MixError(f"bed file {path} is {length:.2f}s, too short to loop over a {c['span']:.2f}s cue")
        copies = 1 if length >= c["span"] else math.ceil((c["span"] - BED_LOOP_XFADE) / (length - BED_LOOP_XFADE)) + 1
        # a loop is the file read once per copy, each copy crossfaded into the next (separate inputs: two
        # branches of one asplit do not chain through acrossfade)
        inputs += ["-i", str(path)] * copies
        lab = f"b{len(beds)}"
        chain = f"[{n}:a]aformat=sample_rates={RATE}:channel_layouts=stereo"
        if copies > 1:
            prev = f"[{n}:a]"
            for k in range(1, copies):
                steps.append(f"{prev}[{n + k}:a]acrossfade=d={BED_LOOP_XFADE}[{lab}x{k}]")
                prev = f"[{lab}x{k}]"
            chain = prev + f"aformat=sample_rates={RATE}:channel_layouts=stereo"
        steps.append(chain + f",atrim=duration={c['span']:.3f},afade=t=in:d={BED_FADE_IN},"
                     f"afade=t=out:st={max(0.0, c['span'] - BED_FADE_OUT):.3f}:d={BED_FADE_OUT},"
                     f"volume={c['gain_db']}dB,adelay={round(c['start'] * 1000)}:all=1[{lab}]")
        beds.append(f"[{lab}]")
        n += copies

    def bus(parts: list[str], name: str) -> None:
        if parts:
            steps.append("".join(parts) + f"amix=inputs={len(parts)}:normalize=0,apad=whole_dur={dur:.3f}[{name}]")
        else:
            steps.append(f"anullsrc=r={RATE}:cl=stereo,atrim=duration={dur:.3f}[{name}]")
    bus(games, "game")
    bus(beds, "bed")
    sc = ":".join(f"{k}={v}" for k, v in DUCK.items())
    steps += [f"[game][vk1]sidechaincompress={sc}[gd]", f"[bed][vk2]sidechaincompress={sc}[bd]",
              "[bd]asplit=2[bd1][bedstem]",
              f"[v][gd][bd1]amix=inputs=3:normalize=0,atrim=duration={dur:.3f}[pre]"]
    return inputs, ";".join(steps)


def _rms_windows(path: Path) -> list[float]:
    """RMS (linear, 0..1) per WINDOW of a file, read as 8 kHz mono 16-bit."""
    raw = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "-"], check=True, capture_output=True).stdout
    a = array.array("h", raw)
    n = int(8000 * WINDOW)
    return [math.sqrt(sum(x * x for x in a[i:i + n]) / n) / 32768 for i in range(0, len(a) - n + 1, n)]


def ducking(voice: Path, bedstem: Path, cues: list[dict]) -> dict:
    """How far the bed sits lower while the voice speaks, over the cues' steady parts (fades excluded)."""
    if not cues:
        return {"ducking_db": None, "reason": "no bed", "active": 0, "silent": 0}
    v, b = _rms_windows(voice), _rms_windows(bedstem)
    thr = 10 ** (ACTIVE_DBFS / 20)
    act, sil = [], []
    for i in range(min(len(v), len(b))):
        t = i * WINDOW
        if not any(c["start"] + BED_FADE_IN <= t and t + WINDOW <= c["end"] - BED_FADE_OUT for c in cues):
            continue
        (act if v[i] > thr else sil).append(b[i])
    if not act or not sil:
        return {"ducking_db": None, "active": len(act), "silent": len(sil),
                "reason": "no voice-active window" if not act else "no silent window under a bed"}

    def db(xs):
        return 20 * math.log10(max(math.sqrt(sum(x * x for x in xs) / len(xs)), 1e-9))
    return {"ducking_db": round(db(sil) - db(act), 2), "active": len(act), "silent": len(sil)}


def mix(m: dict, run_dir: Path, out: Path) -> dict:
    """Mix, normalise and measure; write `out` (48 kHz stereo 16-bit) and work/mix.json; return the report."""
    work = run_dir / "work"
    pre, stem = work / "premix.wav", work / "stem_bed.wav"
    inputs, graph = _graph(m, run_dir)
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *inputs, "-filter_complex", graph,
                    "-map", "[pre]", "-c:a", "pcm_f32le", str(pre), "-map", "[bedstem]", "-c:a", "pcm_s16le",
                    str(stem)], check=True)
    target, tp = m["mix"]["target_lufs"], m["mix"]["true_peak"]
    first = measure(pre, target, tp)
    report = {"target_lufs": target, "true_peak_target": tp, "premix": {k: first[k] for k in
              ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")},
              "gains": {"voice_db": m["mix"]["voice_db"],
                        "game_db": {s["id"]: s.get("game_db") for s in m["shots"] if s["kind"] == "capture"},
                        "bed_db": {c["id"]: c["gain_db"] for c in m.get("beds", [])}},
              "compressor": DUCK, "window_s": WINDOW, "active_threshold_dbfs": ACTIVE_DBFS}
    if first["input_i"] in ("-inf", "inf") or float(first["input_i"]) < -70:
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", str(pre), "-c:a", "pcm_s16le",
                        "-ar", str(RATE), str(out)], check=True)
        report.update(normalised=False, reason="the pre-mix is silent")
    else:
        af = (f"loudnorm=I={target}:TP={tp}:LRA=11:measured_I={first['input_i']}:measured_TP={first['input_tp']}:"
              f"measured_LRA={first['input_lra']}:measured_thresh={first['input_thresh']}:"
              f"offset={first['target_offset']}:linear=true:print_format=json,aresample={RATE}")
        res = subprocess.run(["ffmpeg", "-nostdin", "-y", "-hide_banner", "-i", str(pre), "-af", af,
                              "-c:a", "pcm_s16le", "-ar", str(RATE), str(out)], capture_output=True, text=True)
        if res.returncode:
            raise MixError(f"loudness pass failed: {res.stderr.strip()[-400:]}")
        applied = json.loads(res.stderr[res.stderr.rindex("{"):res.stderr.rindex("}") + 1])
        final = measure(out, target, tp)
        report.update(normalised=True, applied={"normalization_type": applied.get("normalization_type"),
                                                "target_offset": applied.get("target_offset")},
                      output={"i": float(final["input_i"]), "tp": float(final["input_tp"])})
    report.update(ducking(work / "voice.wav", stem, m.get("beds", [])))
    (work / "mix.json").write_text(json.dumps(report, indent=2) + "\n")
    if report.get("normalised"):
        i, p = report["output"]["i"], report["output"]["tp"]
        if abs(i - target) > LUFS_TOL or p > tp + TP_ALLOWANCE:
            raise MixError(f"mix is {i} LUFS / {p} dBTP, target {target} LUFS ±{LUFS_TOL} / {tp} dBTP "
                           f"(+{TP_ALLOWANCE}); pre-mix {report['premix']}")
    return report
