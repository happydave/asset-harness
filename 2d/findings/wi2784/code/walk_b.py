#!/usr/bin/env python3
"""WI 2784 arm (b): a posed-start Wan2.2 walk on magenta, WI 2839's cell B3walk (fp8_scaled, no LoRA, 81 f, high-noise
steps 0-7 of 20, first and last frame pinned to the start still, 480x832) with the scene changed from green to magenta.

  walk_b.py --seed N --image START.png --out DIR [--server http://127.0.0.1:7124]

Run on ai2 with /opt/comfyui-env/bin/python from a tree holding rigged-avatars/wan_action/drive.py,
rigged-avatars/video_fit/gen.py and music-video/prototypes/generate_clip.py, all unchanged.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "ah"
sys.path.insert(0, str(ROOT / "rigged-avatars/wan_action"))
import drive  # noqa: E402

SCENE = "plain flat magenta background, even lighting."
PROMPT = (f"The person walks on the spot {drive.WALK_BODY}, and does not move across the screen. "
          f"Side view, full body visible, static camera, {SCENE}")
REFUSED = ("lora", "dwpose", "openpose", "preprocessor")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--image", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--server", default="http://127.0.0.1:7124")
    a = ap.parse_args()
    drive.PROMPTS["walk_in_place"] = PROMPT
    c = drive.CELLS["B3walk"]
    tag = f"B_walk_s{a.seed}"
    name = drive.gen.upload(a.server, a.image)
    g, high = drive.build(name, c, a.seed, 20)
    bad = [n["class_type"] for n in g.values() if any(w in n["class_type"].lower() for w in REFUSED)]
    if bad:
        raise SystemExit(f"refused: {bad}")
    g["52"]["inputs"]["filename_prefix"] = f"wi2784/{tag}"
    meta = {"cell": "B3walk (magenta)", "seed": a.seed, "steps": 20, "high_steps": high, "image": str(a.image), **c,
            "prompt_text": PROMPT, "negative_text": drive.NEGATIVES[c["negative"]]}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"{tag}.cell.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    drive.gen.run(a.server, g, a.out, tag)


if __name__ == "__main__":
    main()
