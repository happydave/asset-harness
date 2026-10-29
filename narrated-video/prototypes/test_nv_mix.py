#!/usr/bin/env python3
"""Checks for nv_mix.py on synthetic tones. Plain `python3 test_nv_mix.py`; needs ffmpeg."""
import array
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import nv_mix as NM

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


def ff(*a):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *a], check=True)


def voice(run, dur, spans):
    """A mono 48 kHz voice track: a 440 Hz tone inside each (start, end) span, silence elsewhere."""
    (run / "work").mkdir(parents=True, exist_ok=True)
    expr = "+".join(f"between(t\\,{a}\\,{b})" for a, b in spans) or "0"   # lavfi reads a bare comma as a filter break
    ff("-f", "lavfi", "-i", f"aevalsrc=0.3*sin(2*PI*440*t)*({expr}):s=48000:d={dur}", "-ac", "1",
       "-c:a", "pcm_s16le", str(run / "work" / "voice.wav"))


def bed_file(path, seconds, freq=220):
    path.parent.mkdir(parents=True, exist_ok=True)
    ff("-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={seconds}", "-af", "volume=0.5",
       "-ac", "2", str(path))


def manifest(dur, beds=(), shots=None, mix=None):
    return {"duration": dur, "mix": {**NM.MIX_DEFAULTS, **(mix or {})}, "beds": list(beds),
            "shots": shots or [{"id": "s", "kind": "card", "start": 0.0, "end": dur}]}


def cue(start, end, asset="beds/b.flac", gain=-20.0):
    return {"id": "cue0", "start": start, "end": end, "span": end - start, "asset": asset, "gain_db": gain}


def rms_db_af(path, af, t0, t1):
    raw = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path), "-af", af, "-ac", "1", "-ar",
                          "8000", "-f", "s16le", "-"], check=True, capture_output=True).stdout
    a = array.array("h", raw)[int(t0 * 8000):int(t1 * 8000)]
    return 20 * math.log10(max(math.sqrt(sum(x * x for x in a) / max(len(a), 1)) / 32768, 1e-9))


def rms_db(path, t0, t1):
    w = NM._rms_windows(path)
    xs = w[int(t0 / NM.WINDOW):int(t1 / NM.WINDOW)]
    return 20 * math.log10(max(math.sqrt(sum(x * x for x in xs) / len(xs)), 1e-9))


def main():
    beds = {"m": {"tags": "instrumental pads", "bpm": 70, "key": "A minor", "seed": 1, "gain_db": -20.0}}
    secs = [{"id": "A", "start": 0.0, "end": 10.0}, {"id": "B", "start": 10.0, "end": 20.0},
            {"id": "C", "start": 20.0, "end": 25.0}, {"id": "D", "start": 25.0, "end": 30.0}]
    c = NM.build_cues(beds, secs[:3], {"A": "m", "B": "m", "C": None})
    check("consecutive sections on one bed make one cue", [(x["start"], x["end"]) for x in c] == [(0.0, 20.0)], str(c))
    c = NM.build_cues(beds, secs, {"A": "m", "B": "m", "C": None, "D": "m"})
    check("a bed named again after a gap makes a second cue",
          [(x["start"], x["end"]) for x in c] == [(0.0, 20.0), (25.0, 30.0)], str(c))
    check("a 47.2 s span generates 50 s", NM.gen_length(47.2) == 50)
    check("a 400 s span generates the 180 s cap", NM.gen_length(400) == 180)
    k = NM.bed_key(beds["m"], 50)
    check("the seed changes the key", NM.bed_key({**beds["m"], "seed": 2}, 50) != k)
    check("the gain does not change the key", NM.bed_key({**beds["m"], "gain_db": -6}, 50) == k)
    check("the length changes the key", NM.bed_key(beds["m"], 51) != k)

    with tempfile.TemporaryDirectory() as d:
        run = Path(d)
        voice(run, 12, [(2, 5), (7, 10)])
        bed_file(run / "beds" / "b.flac", 14)
        rep = NM.mix(manifest(12, [cue(0, 12)]), run, run / "work" / "mix.wav")
        check("the bed ducks at least 6 dB under the voice", rep["ducking_db"] is not None and rep["ducking_db"] >= 6,
              str({k: rep.get(k) for k in ("ducking_db", "active", "silent", "reason")}))
        check("the report counts both window sets", rep["active"] > 0 and rep["silent"] > 0)
        check("the mix is -16 LUFS +-1", abs(rep["output"]["i"] + 16) <= 1, str(rep["output"]))
        check("the true peak is at most -0.5 dBTP", rep["output"]["tp"] <= -0.5, str(rep["output"]))
        check("the report records the pre-mix and the gains", "input_i" in rep["premix"] and rep["gains"]["bed_db"]
              == {"cue0": -20.0})
        hot = NM.mix(manifest(12, [cue(0, 12)], mix={"voice_db": 10.0}), run, run / "work" / "mix.wav")
        check("a pre-mix 10 dB hot still lands on target",
              abs(hot["output"]["i"] + 16) <= 1 and float(hot["premix"]["input_i"]) > -10, str(hot["premix"]))

        voice(run, 12, [(0, 12)])
        try:
            rep = NM.mix(manifest(12, [cue(0, 12)]), run, run / "work" / "mix.wav")
            check("with no silent window the ducking figure is null, with a reason",
                  rep["ducking_db"] is None and "silent" in rep.get("reason", ""), str(rep))
        except Exception as e:   # a crash is not a null figure
            check("with no silent window the ducking figure is null, with a reason", False, f"{type(e).__name__}: {e}")

        # the game bus: a capture's own audio, placed in its slot
        voice(run, 12, [])
        (run / "captures").mkdir(exist_ok=True)
        ff("-f", "lavfi", "-i", "testsrc=s=320x240:r=30:d=6", "-f", "lavfi", "-i",
           "sine=frequency=1000:sample_rate=48000:duration=6", "-shortest", "-pix_fmt", "yuv420p",
           str(run / "captures" / "g.mp4"))
        shots = [{"id": "s0", "kind": "card", "start": 0.0, "end": 4.0},
                 {"id": "g", "kind": "capture", "start": 4.0, "end": 8.0, "asset": "captures/g.mp4", "in_point": 0.0,
                  "game_db": -14.0},
                 {"id": "s2", "kind": "card", "start": 8.0, "end": 12.0}]
        NM.mix(manifest(12, shots=shots), run, run / "work" / "mix.wav")
        mixwav = run / "work" / "mix.wav"
        inside, before, after = rms_db(mixwav, 4.3, 7.7), rms_db(mixwav, 0.5, 3.9), rms_db(mixwav, 8.1, 11.5)
        check("the game audio sounds inside its slot", inside > -40, f"{inside:.1f}")
        check("... and not before or after it", before < -50 and after < -50, f"{before:.1f} / {after:.1f}")

        # the game bus is ducked too: a capture tone all the way under voice bursts, no bed
        voice(run, 12, [(2, 5), (7, 10)])
        ff("-f", "lavfi", "-i", "testsrc=s=320x240:r=30:d=12", "-f", "lavfi", "-i",
           "sine=frequency=1000:sample_rate=48000:duration=12", "-shortest", "-pix_fmt", "yuv420p",
           str(run / "captures" / "long.mp4"))
        NM.mix(manifest(12, shots=[{"id": "g", "kind": "capture", "start": 0.0, "end": 12.0,
                                    "asset": "captures/long.mp4", "in_point": 0.0, "game_db": -6.0}]),
               run, run / "work" / "mix.wav")
        band = "bandpass=f=1000:width_type=q:w=30"
        talk = rms_db_af(mixwav, band, 2.6, 4.6)
        quiet = rms_db_af(mixwav, band, 5.6, 6.6)
        check("the game bus ducks at least 6 dB under the voice", quiet - talk >= 6, f"{quiet:.1f} vs {talk:.1f}")

        # a bed shorter than its cue loops
        bed_file(run / "beds" / "short.flac", 5)
        NM.mix(manifest(12, [cue(0, 12, asset="beds/short.flac")]), run, run / "work" / "mix.wav")
        late = rms_db(mixwav, 8.0, 9.5)
        check("a 5 s bed on a 12 s cue still sounds at 8-9.5 s", late > -50, f"{late:.1f}")

        bed_file(run / "beds" / "tiny.flac", 1.5)
        try:
            NM.mix(manifest(12, [cue(0, 12, asset="beds/tiny.flac")]), run, run / "work" / "mix.wav")
            check("a bed too short to loop refuses", False, "mixed")
        except Exception as e:
            check("a bed too short to loop refuses, naming it", isinstance(e, NM.MixError) and "tiny.flac" in str(e),
                  f"{type(e).__name__}: {e}")
        try:
            NM.mix(manifest(12, [cue(0, 12, asset="beds/missing.flac")]), run, run / "work" / "mix.wav")
            check("a missing bed file refuses", False, "mixed")
        except Exception as e:
            check("a missing bed file refuses, naming it", isinstance(e, NM.MixError) and "missing.flac" in str(e),
                  f"{type(e).__name__}: {e}")

        # the guard: an off-target result is refused with its evidence
        real = NM.measure
        calls = []

        def fake(path, target, tp):
            calls.append(path)
            r = real(path, target, tp)
            return {**r, "input_i": "-11.0"} if Path(path).name == "mix.wav" else r
        NM.measure = fake
        try:
            NM.mix(manifest(12, [cue(0, 12)]), run, run / "work" / "mix.wav")
            check("an off-target mix is refused", False, "accepted")
        except Exception as e:
            check("an off-target mix is refused with its measurements",
                  isinstance(e, NM.MixError) and "-11.0 LUFS" in str(e) and "pre-mix" in str(e),
                  f"{type(e).__name__}: {e}")
        finally:
            NM.measure = real

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all nv_mix checks passed")


if __name__ == "__main__":
    main()
