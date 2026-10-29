#!/usr/bin/env python3
"""Write stand-in capture clips for testing a script before the owner records anything.

    python3 make_synthetic_captures.py [--tone] <run-dir> <shot-id>[=seconds] ...

Each clip is a moving test pattern at 1920x1080, 60 fps, written to <run-dir>/captures/<shot-id>.mp4
(default 12 s); with --tone it also carries a 600 Hz tone as stand-in game audio, at about real game level. They are placeholders for
checking timing and the mix, never footage.
"""
import subprocess
import sys
from pathlib import Path


def main() -> None:
    args = sys.argv[1:]
    tone = "--tone" in args
    args = [a for a in args if a != "--tone"]
    run = Path(args[0])
    (run / "captures").mkdir(parents=True, exist_ok=True)
    for arg in args[1:]:
        sid, _, secs = arg.partition("=")
        d = float(secs or 12)
        out = run / "captures" / f"{sid}.mp4"
        # lavfi's sine is 1/8 amplitude (about -21 dBFS RMS), near the level of real game audio
        audio = ["-f", "lavfi", "-i", f"sine=frequency=600:sample_rate=48000:duration={d}",
                 "-c:a", "aac", "-shortest"] if tone else []
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"testsrc2=s=1920x1080:r=60:d={d}", *audio, "-pix_fmt", "yuv420p", str(out)], check=True)
        print(out)


if __name__ == "__main__":
    main()
