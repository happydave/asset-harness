#!/usr/bin/env python3
"""Instrumental music to play behind demos: calm, inspirational, several takes of each style.

    python3 demo_music.py generate --server http://127.0.0.1:7124   # raw FLAC and a recipe per take
    python3 demo_music.py master                                    # level-matched FLAC and MP3

Uses the music-video song graph (ACE-Step 1.5 turbo) with empty lyrics. A take already on disk is
kept, so an interrupted run resumes.
"""
import argparse
import array
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "music-video" / "prototypes"))
import comfy_client  # noqa: E402
import generate_song  # noqa: E402

SEEDS = (3101, 3102, 3103)
SECONDS = 150.0
CHECKPOINT = "turbo"
# The model's output often passes full scale, which SaveAudio flattens; it is turned down before the save.
HEADROOM_DB = -6
TARGET_LUFS = -16.0
CEILING_DBTP = -1.0
# The model fills the end of its fixed length with silence once the music has resolved; one second stays.
TRIM_TAIL = "areverse,silenceremove=start_periods=1:start_silence=1:start_threshold=-60dB,areverse"

# `use` is what the style is for: "music" stands on its own, "narrated" goes under a voice, so
# its tags ask for sparse music with no lead line.
TRACKS = [
    {"name": "felt_piano_strings", "use": "music", "bpm": 72, "key": "D major",
     "tags": "instrumental, modern classical, soft felt piano melody, warm string ensemble, gentle cello, "
             "calm, hopeful, inspirational, intimate, slow build, no vocals, 72 BPM"},
    {"name": "fingerpicked_guitar", "use": "music", "bpm": 88, "key": "G major",
     "tags": "instrumental, acoustic folk, fingerpicked acoustic guitar, soft shaker, light upright bass, "
             "warm piano accents, friendly, optimistic, relaxed, sunny, no vocals, 88 BPM"},
    {"name": "warm_synth_pulse", "use": "music", "bpm": 96, "key": "A major",
     "tags": "instrumental, melodic electronic, warm analog synth pads, soft pulsing arpeggio, round sub bass, "
             "light electronic percussion, calm, forward-looking, uplifting, clean, no vocals, 96 BPM"},
    {"name": "marimba_strings", "use": "music", "bpm": 104, "key": "C major",
     "tags": "instrumental, light contemporary, marimba ostinato, pizzicato strings, soft hand percussion, "
             "warm bass, bright, curious, gentle, positive, no vocals, 104 BPM"},
    {"name": "cinematic_rise", "use": "music", "bpm": 76, "key": "E major",
     "tags": "instrumental, light cinematic, soft piano, legato strings, warm french horn, gentle swells, "
             "gradual rise, inspirational, hopeful, wide, no heavy drums, no vocals, 76 BPM"},
    {"name": "ambient_guitar", "use": "narrated", "bpm": 70, "key": "E major",
     "tags": "instrumental, ambient, clean electric guitar swells, long reverb, soft low pads, sparse, "
             "steady, peaceful, hopeful, no drums, no lead melody, no vocals, 70 BPM"},
    {"name": "lofi_keys", "use": "narrated", "bpm": 76, "key": "F major",
     "tags": "instrumental, lo-fi, mellow electric piano chords, soft brushed beat, round bass, tape warmth, "
             "sparse, even, relaxed, warm, no lead melody, no vocals, 76 BPM"},
    {"name": "minimal_pads", "use": "narrated", "bpm": 60, "key": "C major",
     "tags": "instrumental, minimal ambient, soft evolving synth pads, occasional low piano notes, airy, "
             "very sparse, even, calm, gentle warmth, no drums, no lead melody, no vocals, 60 BPM"},
]

# The seeds the owner kept, 2026-12-25.
KEPT = {
    "felt_piano_strings": (3101, 3102, 3103),
    "fingerpicked_guitar": (3101, 3102, 3103),
    "warm_synth_pulse": (3101, 3102, 3103),
    "marimba_strings": (3101, 3103),
    "cinematic_rise": (3103,),
    "ambient_guitar": (3101, 3102, 3103),
    "lofi_keys": (3102, 3103),
    "minimal_pads": (3101, 3102),
}


def takes(args):
    for t in TRACKS:
        for seed in SEEDS:
            if args.only and args.only not in (t["name"], f"{t['name']}_{seed}"):
                continue
            yield t, seed, f"{t['name']}_{seed}"


def generate(args) -> None:
    raw = args.out / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for t, seed, name in takes(args):
        recipe_path = raw / f"{name}.json"
        if recipe_path.exists():
            print(f"{name}: kept")
            continue
        spec = {**t, "lyrics": "", "seconds": SECONDS}
        graph = generate_song.build_graph(spec, seed, f"demo_music/{name}", checkpoint=CHECKPOINT)
        graph["11"] = {"class_type": "AudioAdjustVolume", "inputs": {"audio": ["9", 0], "volume": HEADROOM_DB}}
        graph["10"]["inputs"]["audio"] = ["11", 0]
        start = time.time()
        path = comfy_client.run_job(args.server, graph, raw / name, kinds=("audio",), label=name)[0]
        took = round(time.time() - start, 1)
        recipe_path.write_text(json.dumps(
            {"name": name, **spec, "seed": seed, "checkpoint": CHECKPOINT, "file": path.name,
             "generation_s": took, "graph": graph}, indent=2) + "\n")
        print(f"{name}: {took} s", flush=True)


def measure(path: Path) -> dict:
    """EBU R128 integrated loudness (LUFS), true peak (dBTP) and loudness range (LU)."""
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                          "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    summary = err[err.rindex("Summary:"):]
    return {key: float(re.search(rf"^\s*{label}:\s+(\S+) ", summary, re.M)[1])
            for key, label in (("lufs", "I"), ("peak", "Peak"), ("range", "LRA"))}


def duration(path: Path) -> float:
    return round(float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                       str(path)], capture_output=True, text=True, check=True).stdout), 2)


def shape(path: Path, points: int = 120) -> list[float]:
    """RMS level over the take in `points` steps, each a share of the loudest."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    pcm = array.array("h", raw)
    n = len(pcm) // points
    rms = [(sum(x * x for x in pcm[i * n:(i + 1) * n]) / n) ** 0.5 for i in range(points)]
    return [round(v / max(rms), 3) for v in rms]


def master_one(args, t: dict, seed: int, name: str) -> dict:
    out = args.out / "mastered"
    recipe = json.loads((args.out / "raw" / f"{name}.json").read_text())
    src = args.out / "raw" / recipe["file"]
    before = measure(src)
    # Pure gain keeps the dynamics; the ceiling wins, so a peaky take can end up under the target.
    gain = min(TARGET_LUFS - before["lufs"], CEILING_DBTP - before["peak"])
    flac, mp3 = out / f"{name}.flac", out / f"{name}.mp3"
    base = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    subprocess.run([*base, "-i", str(src), "-af", f"{TRIM_TAIL},volume={gain:.3f}dB", str(flac)], check=True)
    subprocess.run([*base, "-i", str(flac), "-c:a", "libmp3lame", "-b:a", "128k", str(mp3)], check=True)
    after = measure(flac)
    print(f"{name}: {before['lufs']:.1f} -> {after['lufs']:.1f} LUFS, peak {after['peak']:.1f} dBTP, "
          f"range {after['range']:.1f} LU", flush=True)
    return {"name": name, "style": t["name"], "use": t["use"], "seed": seed, "bpm": t["bpm"], "key": t["key"],
            "gain_db": round(gain, 2), "lufs": after["lufs"], "true_peak_dbtp": after["peak"],
            "range_lu": after["range"], "seconds": duration(flac), "shape": shape(flac)}


def master(args) -> None:
    out = args.out / "mastered"
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda take: master_one(args, *take), takes(args)))
    if not args.only:
        (out / "levels.json").write_text(json.dumps(rows, indent=2) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=("generate", "master"))
    ap.add_argument("--server", default="http://127.0.0.1:7124")
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "outputs" / "demo")
    ap.add_argument("--only", help="one style, or one take such as lofi_keys_3101")
    args = ap.parse_args()
    {"generate": generate, "master": master}[args.command](args)


if __name__ == "__main__":
    main()
