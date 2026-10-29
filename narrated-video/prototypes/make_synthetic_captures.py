#!/usr/bin/env python3
"""Write stand-in capture clips for testing a script before the owner records anything.

    python3 make_synthetic_captures.py <run-dir> <shot-id>[=seconds] ...

Each clip is a moving test pattern at 1920x1080, 60 fps, written to <run-dir>/captures/<shot-id>.mp4
(default 12 s). They are placeholders for checking timing, never footage.
"""
import subprocess
import sys
from pathlib import Path


def main() -> None:
    run = Path(sys.argv[1])
    (run / "captures").mkdir(parents=True, exist_ok=True)
    for arg in sys.argv[2:]:
        sid, _, secs = arg.partition("=")
        out = run / "captures" / f"{sid}.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"testsrc2=s=1920x1080:r=60:d={float(secs or 12)}", "-pix_fmt", "yuv420p", str(out)],
                       check=True)
        print(out)


if __name__ == "__main__":
    main()
