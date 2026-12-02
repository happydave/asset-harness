#!/usr/bin/env python3
"""WI 2877 cells over WI 2784's Wan-Animate-2 graph (a2784.animate, unchanged): one 33 f clip per drive and seed.

  cells.py --dir ~/wi2877 [--seeds 1,2] [--only PREFIX] [--order smoke|all]

Inputs in DIR/input: anchor_left.png (WI 2784's reframed left anchor) and drive_<cell>.mp4. Run records in DIR/runs,
frames in DIR/out/<name>/; a job whose record exists is skipped. a2784.run refuses LoRA and pose-estimator nodes.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a2784 as A  # noqa: E402

PROMPTS = {
    "chest": "a grey mannequin in a boxing guard is hit, the guard drops and the head snaps back, then it settles into "
             "a relaxed stand",
    "head": "a grey mannequin in a boxing guard is hit on the head, the head snaps back, then dips forward and down, "
            "then it settles into a relaxed stand",
}
SEED1 = ["x3b4_chest", "snap_chest", "x1b4_chest", "x3b4_head", "snap_head", "x1b4_head", "static",
         "x3b12_chest", "x3b12_head"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--seeds", default="1,2")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    d = Path(a.dir).expanduser()
    (d / "runs").mkdir(exist_ok=True)
    A.POSE_PROMPT.update(PROMPTS)
    for seed in (int(s) for s in a.seeds.split(",")):
        for cell in SEED1:
            if cell == "static" and seed != 1:
                continue
            hit = "chest" if cell == "static" else cell.split("_")[1]
            name = f"{cell}_s{seed}"
            if not name.startswith(a.only) or (d / "runs" / f"{name}.run.json").exists():
                continue
            video = f"drive_{cell}.mp4"
            g = A.animate("anchor_left.png", video, hit, 33, seed, name)
            A.run(d, name, g, {"cell": cell, "seed": seed, "ref": "anchor_left.png", "video": video,
                               "positive": A.ANIM_POSITIVE, "pose_prompt": PROMPTS[hit]})
    print("plan done", flush=True)


if __name__ == "__main__":
    main()
