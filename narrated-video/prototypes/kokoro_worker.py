#!/usr/bin/env python3
"""Synthesise paragraphs with Kokoro-82M. Runs inside narrated-video/.venv, called by nv_voices.py.

    narrated-video/.venv/bin/python kokoro_worker.py <request.json>

The request names the paragraphs, voice, seed, speed and an output folder; the worker writes one 24 kHz
WAV per paragraph and prints a JSON result. Torch's seed is set before every paragraph: Kokoro is
bit-identical across runs only when seeded.
"""
import json
import sys
import time
from importlib.metadata import version
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from huggingface_hub.constants import HF_HUB_CACHE
from kokoro import KPipeline

REPO = "hexgrad/Kokoro-82M"
RATE = 24000


def snapshot_revision() -> str:
    """The weights' Hugging Face snapshot hash, read from the cache the pipeline loaded from."""
    snaps = Path(HF_HUB_CACHE) / f"models--{REPO.replace('/', '--')}" / "snapshots"
    revs = sorted(p.name for p in snaps.iterdir()) if snaps.is_dir() else []
    return revs[-1] if len(revs) == 1 else ",".join(revs) or "unknown"


def main() -> None:
    req = json.loads(Path(sys.argv[1]).read_text())
    out = Path(req["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    pipe = KPipeline(lang_code="a", repo_id=REPO)
    load_s = time.time() - t0
    files, synth_s, audio_s = [], 0.0, 0.0
    for i, text in enumerate(req["paragraphs"]):
        torch.manual_seed(req["seed"])
        t1 = time.time()
        parts = [a.numpy() for _, _, a in pipe(text, voice=req["voice"], speed=req["speed"])]
        audio = np.concatenate(parts)
        synth_s += time.time() - t1
        audio_s += len(audio) / RATE
        path = out / f"para{i:02d}.wav"
        sf.write(path, audio, RATE)
        files.append(str(path))
    print(json.dumps({"files": files, "model": REPO, "revision": snapshot_revision(),
                      "kokoro": version("kokoro"), "cache": HF_HUB_CACHE, "load_s": round(load_s, 2),
                      "synth_s": round(synth_s, 2), "audio_s": round(audio_s, 3),
                      "rtf": round(synth_s / audio_s, 3) if audio_s else None}))


if __name__ == "__main__":
    main()
