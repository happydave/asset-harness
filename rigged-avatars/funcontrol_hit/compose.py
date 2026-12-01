"""WI 2850 spike: one control sequence from two control_render outputs, a held pose then the hit clip.

    compose.py --idle POSE_DIR --hit HIT_DIR --out STAGE [--pre 9] [--frames 33] [--static]

POSE_DIR and HIT_DIR are control_render direction folders (`OUT/left`) rendered with the same camera and fill; POSE_DIR's
frame 0 is the held pose (UAL1 Punch_Jab's guard), and the hit was rendered with --one-shot, so its tail holds its last
pose. Frames 0..pre-1 are POSE_DIR's frame 0, the rest the hit's frames 0.. in order. --pre 9 puts the hit's first
frame at the start of a Wan temporal latent (frames 1-4, 5-8, 9-12, ...). --static holds POSE_DIR's frame 0 for every
frame (the negative control). Writes
STAGE/{skeleton,mannequin}/f_NNNN.png and STAGE/skeleton.mp4 (H.264 crf 8, as funcontrol_check.py's prepare).
"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path

FPS = 16


def sequence(pre, frames, static):
    """(source, index) per output frame: ('idle', 0) for the pre-roll, then ('hit', k)."""
    if static:
        return [("idle", 0)] * frames
    return [("idle", 0)] * pre + [("hit", k) for k in range(frames - pre)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--idle", type=Path, required=True)
    ap.add_argument("--hit", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--pre", type=int, default=9)
    ap.add_argument("--frames", type=int, default=33)
    ap.add_argument("--static", action="store_true")
    a = ap.parse_args()
    seq = sequence(a.pre, a.frames, a.static)
    src = {"idle": a.idle, "hit": a.hit}
    for kind in ("skeleton", "mannequin"):
        d = a.out / kind
        d.mkdir(parents=True, exist_ok=True)
        for i, (s, k) in enumerate(seq):
            f = src[s] / kind / f"f_{k:04d}.png"
            if not f.exists():
                raise SystemExit(f"missing {f}")
            shutil.copy(f, d / f"f_{i:04d}.png")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(a.out / "skeleton" / "f_%04d.png"),
                    "-frames:v", str(a.frames), "-c:v", "libx264", "-crf", "8", "-pix_fmt", "yuv420p",
                    str(a.out / "skeleton.mp4")], check=True)
    (a.out / "compose.json").write_text(json.dumps({"idle": str(a.idle), "hit": str(a.hit), "pre": a.pre,
                                                    "frames": a.frames, "static": a.static, "sequence": seq}, indent=1))
    print(f"composed {a.frames} frames in {a.out}")


if __name__ == "__main__":
    main()
