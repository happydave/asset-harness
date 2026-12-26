#!/usr/bin/env python3
"""Look for a voice in instrumental takes: how loud the separated vocal stem is, and any words in it.

    <music-video/.venv>/bin/python check_instrumental.py --out voice.json a.flac b.flac ...

Demucs puts some lead instruments in its vocal stem, so a loud stem with no words asks for a listen;
it does not prove a voice. Pass a song with singing alongside, to see the check find one.
"""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
import torch
import torchaudio.functional as F
from demucs.apply import apply_model
from demucs.pretrained import get_model
from faster_whisper import WhisperModel

WHISPER_SR = 16000


def decode(path: Path, sr: int) -> torch.Tensor:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return torch.from_numpy(np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).T.copy())


def rms_db(x: np.ndarray) -> float:
    return 20 * float(np.log10(max(np.sqrt(np.mean(x ** 2)), 1e-9)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    demucs = get_model("htdemucs").cuda().eval()
    vocals = demucs.sources.index("vocals")
    whisper = WhisperModel("small", device="cuda", compute_type="int8_float16")
    rows = []
    for path in args.files:
        mix = decode(path, demucs.samplerate)
        ref = mix.mean(0)
        normal = (mix - ref.mean()) / ref.std()
        with torch.no_grad():
            stem = apply_model(demucs, normal[None], device="cuda", shifts=0)[0, vocals].cpu() * ref.std()
        stem_db = rms_db(stem.numpy()) - rms_db(mix.numpy())
        # The loudest second says more than the average: one sung phrase is a small part of a take.
        n = demucs.samplerate
        seconds = [rms_db(s.numpy()) for s in stem.split(n, dim=1)]
        speech = F.resample(stem.mean(0), n, WHISPER_SR).numpy()
        segments, _ = whisper.transcribe(speech, vad_filter=True, condition_on_previous_text=False)
        heard = [{"start": round(s.start, 1), "text": s.text.strip(), "no_speech": round(s.no_speech_prob, 2),
                  "logprob": round(s.avg_logprob, 2)} for s in segments]
        rows.append({"name": path.stem, "vocal_stem_db": round(stem_db, 1),
                     "loudest_second_db": round(max(seconds) - rms_db(mix.numpy()), 1),
                     "at_s": int(np.argmax(seconds)), "heard": heard})
        print(f"{path.stem:32s} stem {stem_db:6.1f} dB  loudest second {rows[-1]['loudest_second_db']:6.1f} dB "
              f"at {rows[-1]['at_s']} s  segments {len(heard)}  {' | '.join(h['text'] for h in heard)[:90]}", flush=True)
    args.out.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
