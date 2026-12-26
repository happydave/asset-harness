#!/usr/bin/env python3
"""Make a looping version of each kept demo take, without its ending.

    <music-video/prototypes/scoring/.venv>/bin/python make_loops.py --demo outputs/demo

A take has a real ending, so repeating the whole file leaves a gap. This finds a point late in the take
whose surroundings sound like those of an early point, cuts between the two, and crossfades the run-up
to the early point over the loop's end. The loop's last sample is then the one before its first.

Writes <demo>/loops/<take>.wav and .ogg, a join/<take>.mp3 that plays across the join, and loops.json.
"""
import argparse
import json
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

from demo_music import KEPT

HOP = 1024
FEATURE_SR = 22050
BEFORE_S, AFTER_S = 2.0, 4.0   # the span round each point that has to match
MIN_LOOP_S = 60.0
CLOSE_ENOUGH = 0.05            # the longest loop wins among those this near the best match
FADE_S = 0.5
JOIN_S = 8.0                   # heard on each side of the join


def features(mono: np.ndarray) -> np.ndarray:
    """One unit-length column a frame: harmony (chroma) beside tone and level (log mel)."""
    mel = librosa.power_to_db(librosa.feature.melspectrogram(y=mono, sr=FEATURE_SR, hop_length=HOP, n_mels=48))
    chroma = librosa.feature.chroma_cqt(y=mono, sr=FEATURE_SR, hop_length=HOP)
    mel = (mel - mel.mean(1, keepdims=True)) / (mel.std() + 1e-9)
    chroma = chroma - chroma.mean(1, keepdims=True)
    parts = [m[:, :min(mel.shape[1], chroma.shape[1])] for m in (mel, chroma)]
    parts = [m / np.sqrt((m ** 2).sum(0).mean()) for m in parts]
    return np.concatenate(parts)


def find_points(f: np.ndarray) -> tuple[int, int, float]:
    """The frames (start, end) of the loop, and how much their surroundings differ: 0 the same, about 2 unrelated."""
    per_s = FEATURE_SR / HOP
    before, after, shortest = (round(x * per_s) for x in (BEFORE_S, AFTER_S, MIN_LOOP_S))
    n = f.shape[1]
    found = []
    for lag in range(shortest, n - after - before):
        d = ((f[:, lag:] - f[:, :n - lag]) ** 2).sum(0) / 2
        total = np.concatenate(([0.0], np.cumsum(d)))
        span = (total[before + after:] - total[:-before - after]) / (before + after)
        i = int(span.argmin())
        found.append((float(span[i]), i + before, i + before + lag))
    limit = min(found)[0] + CLOSE_ENOUGH
    difference, start, end = max((x for x in found if x[0] <= limit), key=lambda x: x[2] - x[1])
    return start, end, difference


def align(mono: np.ndarray, sr: int, start: int, end: int) -> int:
    """Move `end` by up to 60 ms so that the attacks round it land where they do round `start`."""
    hop, half, reach = 128, sr * 2, int(0.06 * sr)
    def attacks(at: int, extra: int) -> np.ndarray:
        return librosa.onset.onset_strength(y=mono[max(0, at - half - extra):at + half + extra], sr=sr, hop_length=hop)
    a, b = attacks(start, 0), attacks(end, reach)
    shifts = len(b) - len(a) + 1
    score = [np.corrcoef(a, b[k:k + len(a)])[0, 1] for k in range(shifts)]
    return end + (int(np.argmax(score)) * hop - reach)


def cut(y: np.ndarray, sr: int, start: int, end: int) -> np.ndarray:
    n = int(FADE_S * sr)
    t = np.linspace(0, np.pi / 2, n)[:, None]
    loop = y[start:end].copy()
    loop[-n:] = loop[-n:] * np.cos(t) + y[start - n:start] * np.sin(t)
    return loop


def join_quality(loop: np.ndarray, sr: int) -> dict:
    """Where the join's change in tone and step in level rank among the loop's own, as percentiles."""
    y = librosa.resample(np.roll(loop, len(loop) // 2, axis=0).mean(1), orig_sr=sr, target_sr=FEATURE_SR)
    mel = librosa.power_to_db(librosa.feature.melspectrogram(y=y, sr=FEATURE_SR, hop_length=HOP, n_mels=48), top_db=None)
    power = np.concatenate(([0.0], np.cumsum(y.astype(np.float64) ** 2)))

    def around(seconds: float) -> tuple[float, float]:
        """Change between the second before a crossfade ending at `seconds` and the second after it."""
        spans = ((seconds - FADE_S - 1, seconds - FADE_S), (seconds, seconds + 1))
        tone = [mel[:, round(a * FEATURE_SR / HOP):round(b * FEATURE_SR / HOP)].mean(1) for a, b in spans]
        level = [10 * np.log10((power[round(b * FEATURE_SR)] - power[round(a * FEATURE_SR)]) / FEATURE_SR + 1e-9)
                 for a, b in spans]
        return float(np.sqrt(((tone[1] - tone[0]) ** 2).mean())), level[1] - level[0]

    middle = len(loop) // 2 / sr
    tone, level = around(middle)
    others = np.array([around(t) for t in np.arange(2, len(loop) / sr - 2, 0.25) if abs(t - middle) > 2])
    return {"tone_percentile": round(float((others[:, 0] < tone).mean() * 100)),
            "level_percentile": round(float((np.abs(others[:, 1]) < abs(level)).mean() * 100)),
            "level_step_db": round(float(level), 1)}


def make(job: tuple[Path, str]) -> dict:
    demo, name = job
    y, sr = sf.read(demo / "mastered" / f"{name}.flac", dtype="float32", always_2d=True)
    mono = y.mean(1)
    i, j, distance = find_points(features(librosa.resample(mono, orig_sr=sr, target_sr=FEATURE_SR)))
    start = round(i * HOP / FEATURE_SR * sr)
    end = align(mono, sr, start, round(j * HOP / FEATURE_SR * sr))
    loop = cut(y, sr, start, end)
    out = demo / "loops"
    n = int(JOIN_S * sr)
    sf.write(out / f"{name}.wav", loop, sr, subtype="PCM_16")
    join = np.concatenate([loop[-n:], loop[:n]])
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(out / f"{name}.wav"), "-c:a", "libvorbis", "-q:a", "6",
                    str(out / f"{name}.ogg")], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", str(y.shape[1]), "-i", "-",
                    "-b:a", "128k", str(out / "join" / f"{name}.mp3")], input=join.astype("<f4").tobytes(), check=True)
    whole = join_quality(y, sr)
    return {"name": name, "start_s": round(start / sr, 3), "end_s": round(end / sr, 3),
            "seconds": round(len(loop) / sr, 2), "difference": round(distance, 3), "peak": round(float(np.abs(loop).max()), 3),
            **join_quality(loop, sr), "whole_take": whole}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--demo", type=Path, default=Path(__file__).parent / "outputs" / "demo")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    (args.demo / "loops" / "join").mkdir(parents=True, exist_ok=True)
    # Percentiles are of the loop's own changes: 50 is ordinary, 100 bigger than any other in it.
    names = [f"{style}_{seed}" for style, seeds in KEPT.items() for seed in seeds]
    # librosa caches its compiled functions beside itself, and workers compiling at once corrupt that cache, which then
    # crashes every later user. Compiling them here first leaves the workers nothing to write.
    noise = np.random.default_rng(0).standard_normal(FEATURE_SR * 12).astype(np.float32)
    features(noise)
    align(noise, FEATURE_SR, FEATURE_SR * 3, FEATURE_SR * 8)
    rows = []
    with ProcessPoolExecutor(args.workers) as pool:
        for r in pool.map(make, [(args.demo, n) for n in names]):
            rows.append(r)
            w = r["whole_take"]
            print(f"{r['name']:26s} {r['start_s']:6.1f}-{r['end_s']:6.1f} s  loop {r['seconds']:6.1f} s  "
                  f"difference {r['difference']:.2f}  join: tone {r['tone_percentile']:3d}, "
                  f"level {r['level_percentile']:3d} ({r['level_step_db']:+5.1f} dB)  peak {r['peak']:.2f}  | whole take: "
                  f"{w['tone_percentile']:3d}, {w['level_percentile']:3d} ({w['level_step_db']:+5.1f} dB)", flush=True)
    (args.demo / "loops" / "loops.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
