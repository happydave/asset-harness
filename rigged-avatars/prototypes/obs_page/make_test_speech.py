#!/usr/bin/env python3
"""Write the fake-microphone clips for `drive_check.py --mic`: speech-like phrases with pauses over quiet room
noise, and room noise alone, loud enough to open an uncalibrated mouth.

  python3 make_test_speech.py --out tmp/live [--tts]

`speech.wav` is synthetic (a buzz at a voice's pitch, shaped into syllables). `--tts` also writes `tts.wav`,
spoken sentences from Kokoro in `narrated-video/.venv` with its cached `af_heart` voice. Levels are RMS in
dBFS: voiced -22, room noise under speech -58, the room clip -40.
"""
import argparse
import json
import math
import os
import random
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

RATE, SECONDS = 48000, 20.0
VOICED_DB, QUIET_DB, ROOM_DB = -22.0, -58.0, -40.0
ROOT = Path(__file__).resolve().parents[3]                 # asset-harness
SENTENCES = ["Hello, and welcome back to the workshop.", "Today we are fitting a new face to the raccoon.",
             "First the eyes, then the mouth.", "Does it follow when I talk?", "Let us find out.",
             "One, two, three, four, five.", "Quiet now.", "And speaking again, a little louder this time."]


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / len(xs))


def db_scale(xs, want_db):
    k = 10 ** (want_db / 20) / rms(xs)
    return [x * k for x in xs]


def noise(n, rnd):
    """Gaussian noise, band-limited to roughly 80 Hz - 6 kHz by one-pole filters."""
    out, lp, hp_in, hp = [], 0.0, 0.0, 0.0
    a_lp = 1 - math.exp(-2 * math.pi * 6000 / RATE)
    a_hp = math.exp(-2 * math.pi * 80 / RATE)
    for _ in range(n):
        lp += a_lp * (rnd.gauss(0, 1) - lp)
        hp = a_hp * (hp + lp - hp_in)
        hp_in = lp
        out.append(hp)
    return out


def speech(rnd):
    """Phrases of 2-6 syllables (120-260 ms each, 20-40 ms dips between), 600-1000 ms pauses."""
    n = int(RATE * SECONDS)
    sig, voiced = [0.0] * n, [False] * n
    t = 0.3
    while True:
        syllables = rnd.randint(2, 6)
        for _ in range(syllables):
            dur, f0 = rnd.uniform(0.12, 0.26), rnd.uniform(110, 140)
            i0, i1 = int(t * RATE), int((t + dur) * RATE)
            if i1 >= n:
                break
            ramp, phase = int(0.03 * RATE), 0.0
            for i in range(i0, i1):
                f = f0 * (1 + 0.08 * (i - i0) / (i1 - i0))            # a slight rising glide
                phase += 2 * math.pi * f / RATE
                env = min(1.0, (i - i0) / ramp, (i1 - i) / ramp)
                env = 0.5 - 0.5 * math.cos(math.pi * env)
                sig[i] = env * sum(math.sin(k * phase) / k for k in range(1, 13))
                voiced[i] = True
            t += dur + rnd.uniform(0.02, 0.04)
        t += rnd.uniform(0.6, 1.0)
        if t * RATE >= n - RATE * 0.3:
            break
    k = 10 ** (VOICED_DB / 20) / rms([s for s, v in zip(sig, voiced) if v])
    room = db_scale(noise(n, rnd), QUIET_DB)
    return [s * k + r for s, r in zip(sig, room)], voiced


def tts(rnd):
    """Kokoro sentences at 24 kHz, upsampled to 48 kHz, 0.8 s apart, over the same quiet room noise."""
    nv = ROOT / "narrated-video"
    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "req.json"
        req.write_text(json.dumps({"paragraphs": SENTENCES, "voice": "af_heart", "seed": 2729, "speed": 1.0,
                                   "out_dir": tmp}))
        env = dict(os.environ, HF_HOME=str(nv / "models"), HF_HUB_OFFLINE="1")
        res = json.loads(subprocess.run([str(nv / ".venv/bin/python"), str(nv / "prototypes/kokoro_worker.py"),
                                         str(req)], env=env, check=True, capture_output=True, text=True)
                         .stdout.strip().splitlines()[-1])
        sig, voiced = [0.0] * int(0.5 * RATE), []
        for f in res["files"]:
            with wave.open(f) as w:
                assert w.getframerate() == RATE // 2 and w.getsampwidth() == 2
                xs = [v / 32768 for v in struct.unpack(f"<{w.getnframes()}h", w.readframes(w.getnframes()))]
            up = [y for a, b in zip(xs, xs[1:] + [0.0]) for y in (a, (a + b) / 2)]
            voiced += up
            sig += up + [0.0] * int(0.8 * RATE)
    win = int(0.02 * RATE)                                   # level of the speech itself, not its gaps
    loud = [x for i in range(0, len(voiced) - win, win) if rms(voiced[i:i + win]) > 0.01 for x in voiced[i:i + win]]
    k = 10 ** (VOICED_DB / 20) / rms(loud)
    room = db_scale(noise(len(sig), rnd), QUIET_DB)
    return [s * k + r for s, r in zip(sig, room)], res


def write(path, xs):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", max(-32767, min(32767, int(x * 32767)))) for x in xs))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--tts", action="store_true")
    a = ap.parse_args()
    out = a.out
    out.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(2729)
    sp, voiced = speech(rnd)
    write(out / "speech.wav", sp)
    write(out / "room.wav", db_scale(noise(int(RATE * SECONDS), rnd), ROOM_DB))
    print(f"speech.wav: {sum(voiced) / len(voiced):.0%} voiced; room.wav at {ROOM_DB} dBFS")
    if a.tts:
        xs, res = tts(rnd)
        write(out / "tts.wav", xs)
        print(f"tts.wav: {len(xs) / RATE:.1f} s, Kokoro {res['kokoro']} at {res['revision'][:12]}")


if __name__ == "__main__":
    main()
