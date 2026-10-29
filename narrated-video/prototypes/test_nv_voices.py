#!/usr/bin/env python3
"""Checks for nv_voices.py. Plain `python3 test_nv_voices.py`.

The owner-recorded checks need only ffmpeg. The Kokoro checks need narrated-video/.venv and skip, saying
so, without it.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import nv_script as S
import nv_voices as V

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + ("" if cond else f" {detail}"))
    if not cond:
        FAILS.append(name)


def _stream(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                          "stream=channels,sample_rate,codec_name", "-of", "json", str(path)],
                         check=True, capture_output=True, text=True)
    return json.loads(out.stdout)["streams"][0]


def _script(backend_voice, narration="One two three.\n\nFour five six."):
    return S.from_dict({"voice": backend_voice, "sections": [
        {"id": "s1", "narration": narration, "shots": [{"id": "a", "kind": "card", "title": "T"}]}]})


def main():
    with tempfile.TemporaryDirectory() as d:
        run = Path(d)
        sc = _script({"backend": "owner-recorded"})
        sec = sc.sections[0]
        try:
            V.take(sec, sc.voice, run)
            check("a missing recording refuses", False, "made a take")
        except Exception as e:  # anything but a VoiceError naming the path is a failure of this check
            check("a missing recording refuses, naming the expected path",
                  isinstance(e, V.VoiceError) and str(run / "recordings" / "s1") in str(e),
                  f"{type(e).__name__}: {e}")

        (run / "recordings").mkdir()
        src = run / "recordings" / "s1.flac"
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "sine=frequency=330:sample_rate=44100:duration=4", "-ac", "2", "-af", "volume=-30dB",
                        str(src)], check=True)
        rec = V.take(sec, sc.voice, run)
        wav = run / rec["path"]
        st = _stream(wav)
        check("the take is mono 48 kHz 16-bit PCM", (st["channels"], st["sample_rate"], st["codec_name"])
              == (1, "48000", "pcm_s16le"), str(st))
        lufs = V.measure_lufs(wav)
        check("the take is at -18 LUFS +-1", abs(lufs - V.LUFS) <= 1.0, f"{lufs}")
        check("the source was well away from -18 LUFS", abs(V.measure_lufs(src) - V.LUFS) > 5,
              f"{V.measure_lufs(src)}")
        check("the recipe carries the recording's sha256",
              rec["recipe"]["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest())
        check("a recording is one span", rec["paragraph_offsets"] == [0.0], str(rec["paragraph_offsets"]))
        check("the take keeps the recording's length", abs(rec["duration"] - 4.0) <= V.DUR_TOL,
              str(rec["duration"]))
        check("a recording aligns as one span of the whole section",
              V.paragraphs_for(sec, rec) == ["One two three. Four five six."], str(V.paragraphs_for(sec, rec)))
        check("the record is written beside the take", (run / "narration" / "s1.json").is_file())

        # normalise() offsets: input i starts after every earlier input plus PARA_GAP each
        a, b = run / "a.wav", run / "b.wav"
        for p, dur in ((a, 1.25), (b, 0.8)):
            subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                            f"sine=frequency=440:sample_rate=24000:duration={dur}", str(p)], check=True)
        offs = V.normalise([a, b], run / "ab.wav")
        check("paragraph 2 starts after paragraph 1 and the gap", offs == [0.0, round(1.25 + V.PARA_GAP, 4)],
              str(offs))
        check("the joined take is both paragraphs plus one gap",
              abs(V._probe_duration(run / "ab.wav") - (1.25 + 0.8 + V.PARA_GAP)) <= V.DUR_TOL)

        # the length guard: a take that probes 0.5 s off its paragraphs' sum is refused
        real = V._probe_duration
        V._probe_duration = lambda p: real(p) + (0.5 if Path(p).name == "ab2.wav" else 0.0)
        try:
            V.normalise([a, b], run / "ab2.wav")
            check("a take off its expected length is refused", False, "accepted")
        except V.VoiceError as e:
            check("a take off its expected length is refused", "expected" in str(e), str(e))
        finally:
            V._probe_duration = real

    real_py = V.KOKORO_PY
    V.KOKORO_PY = Path("/nonexistent/narrated-video/.venv/bin/python")
    try:
        sc = _script({"backend": "kokoro-local", "voice": "af_heart"})
        with tempfile.TemporaryDirectory() as d:
            V.take(sc.sections[0], sc.voice, Path(d))
        check("a missing Kokoro venv refuses", False, "made a take")
    except Exception as e:  # only a VoiceError naming the setup command passes
        check("a missing Kokoro venv refuses, naming the setup command",
              isinstance(e, V.VoiceError) and "setup_kokoro.sh" in str(e), f"{type(e).__name__}: {e}")
    finally:
        V.KOKORO_PY = real_py

    if not V.KOKORO_PY.exists():
        print(f"  SKIP kokoro-local: no {V.KOKORO_PY} (build it with setup_kokoro.sh)")
    else:
        with tempfile.TemporaryDirectory() as d:
            sc = _script({"backend": "kokoro-local", "voice": "af_heart", "seed": 11},
                         "The tank truck carries water.\n\nKI5 built the truck.")
            sec = sc.sections[0]
            r1 = V.take(sec, sc.voice, Path(d) / "r1")
            r2 = V.take(sec, sc.voice, Path(d) / "r2")
            w1, w2 = Path(d) / "r1" / r1["path"], Path(d) / "r2" / r2["path"]
            check("two seeded Kokoro takes are byte-identical", w1.read_bytes() == w2.read_bytes())
            st = _stream(w1)
            check("the Kokoro take is mono 48 kHz", (st["channels"], st["sample_rate"]) == (1, "48000"), str(st))
            p0 = Path(d) / "r1" / "narration" / "s1.paras" / "para00.wav"
            want = round(V._probe_duration(p0) + V.PARA_GAP, 4)
            check("paragraph 2's offset is paragraph 1's length plus the gap, within a sample",
                  abs(r1["paragraph_offsets"][1] - want) <= 1 / 24000, f"{r1['paragraph_offsets']} vs {want}")
            rc = r1["recipe"]
            check("the recipe names model, revision, voice and seed",
                  rc["model"] == "hexgrad/Kokoro-82M" and rc["revision"] not in ("", "unknown")
                  and rc["voice"] == "af_heart" and rc["seed"] == 11, str(rc))
            check("the weights load from the track's models folder",
                  Path(rc["cache"]).resolve().is_relative_to(V.MODELS.resolve()), rc["cache"])

    print()
    if FAILS:
        print(f"FAILED {len(FAILS)}: {', '.join(FAILS)}")
        sys.exit(1)
    print("all nv_voices checks passed")


if __name__ == "__main__":
    main()
