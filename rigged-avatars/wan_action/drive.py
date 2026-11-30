"""WI 2839 spike: one Wan2.2 I2V clip per call, each cell a named edit of video_fit/gen.py's wan_flf graph.

    drive.py --cell A2 --seed 1 --image STILL.png --out DIR [--steps 20] [--server http://127.0.0.1:7124]
    drive.py --list

Every cell runs the fp8_scaled pair, no LoRA, cfg 3.5, euler/simple, shift 5, 480x832 at 16 fps. gen.py is imported
unchanged; gen.run saves the graph and ComfyUI's status in DIR/<tag>.run.json beside the PNG frames.
"""
import argparse
import json
import math
import sys
from pathlib import Path

AH = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(AH / "rigged-avatars/video_fit"))
sys.path.insert(0, str(AH / "music-video/prototypes"))
import gen  # noqa: E402
import generate_clip  # noqa: E402

OURS = "camera movement, camera pan, zoom, cut, scene change, extra person, background change, shadow, floor texture"
OURS_TRACKED = "zoom, cut, scene change, extra person, background change, shadow, floor texture"
NEGATIVES = {
    "wi2789": gen.WAN_NEGATIVE,
    "full": generate_clip.NEGATIVE + ", " + OURS,
    "tracked": generate_clip.NEGATIVE + ", " + OURS_TRACKED,
}

SCENE = "plain flat green background, even lighting."
WALK_BODY = "with long natural strides, heels striking the ground and arms swinging in opposition to the legs"
RUN_BODY = "both feet leaving the ground on each stride, arms pumping"
TRACK = ("The camera tracks alongside at the same speed, keeping the person centred in frame and full body visible. "
         "Side view, " + SCENE)
IN_PLACE = "Side view, full body visible, static camera, " + SCENE
STATIC = "Side view, full body in frame. The camera is completely static, " + SCENE

PROMPTS = {
    "walk_2789": gen.MOVES["walk"],
    "walk_in_place": f"The person walks on the spot {WALK_BODY}, and does not move across the screen. {IN_PLACE}",
    "walk_tracked": f"The person walks steadily to the left {WALK_BODY}. {TRACK}",
    "run_in_place": f"The person runs fast on the spot, {RUN_BODY}, and does not move across the screen. {IN_PLACE}",
    "run_tracked": f"The person runs fast to the left, {RUN_BODY}. {TRACK}",
    "punch": ("The fighter throws one fast, explosive straight right punch, the right arm snapping to full extension at "
              "head height, the hips and shoulders rotating into the punch. " + STATIC),
    "attack_2789": gen.MOVES["attack"],
    "kick": ("The fighter throws one fast, explosive high roundhouse kick with the right leg, the leg swinging up to "
             "head height, the hips and shoulders rotating into the kick. " + STATIC),
    "hit": ("The fighter is struck hard in the chest and recoils sharply backward, the head snapping back, the torso "
            "bending away and one foot stepping back to catch the balance. Side view, full body in frame, the camera is "
            "completely static, " + SCENE),
}


def cell(prompt, neg, frames, split, pin):
    return {"prompt": prompt, "negative": neg, "frames": frames, "split": split, "pin": pin}


CELLS = {
    "A0": cell("walk_2789", "wi2789", 49, "half", True),
    "A1": cell("walk_2789", "full", 49, "half", True),
    "A2": cell("walk_2789", "full", 81, "boundary", False),
    "C1": cell("punch", "full", 81, "boundary", False),
    "C2": cell("attack_2789", "full", 81, "boundary", False),
    "C3": cell("kick", "full", 81, "boundary", False),
    "C4": cell("hit", "full", 81, "boundary", False),
}
for move in ("walk", "run"):
    CELLS[f"B1{move}"] = cell(f"{move}_in_place", "full", 81, "boundary", False)
    CELLS[f"B2{move}"] = cell(f"{move}_tracked", "tracked", 81, "boundary", False)
    CELLS[f"B3{move}"] = cell(f"{move}_in_place", "full", 81, "boundary", True)
    CELLS[f"B4{move}"] = cell(f"{move}_tracked", "tracked", 81, "boundary", True)


def boundary_steps(steps, shift=5.0, boundary=0.9):
    """High-noise steps: those whose starting sigma, sigma = shift*t / (1 + (shift-1)*t) at t = 1 - k/steps, is >= boundary."""
    return sum(1 for k in range(steps) if shift * (1 - k / steps) / (1 + (shift - 1) * (1 - k / steps)) >= boundary)


def build(name, c, seed, steps):
    g = gen.wan_flf(name, PROMPTS[c["prompt"]], seed, frames=c["frames"], steps=steps, dtype="fp8_scaled")
    g["4"]["inputs"]["text"] = NEGATIVES[c["negative"]]
    high = steps // 2 if c["split"] == "half" else boundary_steps(steps)
    g["40"]["inputs"]["end_at_step"] = high
    g["41"]["inputs"]["start_at_step"] = high
    if not c["pin"]:
        flf = g["30"]["inputs"]
        g["30"] = {"class_type": "WanImageToVideo",
                   "inputs": {k: flf[k] for k in ("positive", "negative", "vae", "width", "height", "length",
                                                  "batch_size", "start_image")}}
    return g, high


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cell", choices=sorted(CELLS))
    ap.add_argument("--seed", type=int)
    ap.add_argument("--image", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--server", default="http://127.0.0.1:7124")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for k in sorted(CELLS):
            print(k, json.dumps(CELLS[k]))
        print("boundary 20:", boundary_steps(20), "40:", boundary_steps(40))
        return
    c = CELLS[a.cell]
    tag = f"{a.cell}_s{a.seed}" + ("" if a.steps == 20 else f"_st{a.steps}")
    name = gen.upload(a.server, a.image)
    g, high = build(name, c, a.seed, a.steps)
    g["52"]["inputs"]["filename_prefix"] = f"wi2839/{tag}"
    meta = {"cell": a.cell, "seed": a.seed, "steps": a.steps, "high_steps": high, "image": str(a.image), **c,
            "prompt_text": PROMPTS[c["prompt"]], "negative_text": NEGATIVES[c["negative"]]}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"{tag}.cell.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    gen.run(a.server, g, a.out, tag)


if __name__ == "__main__":
    main()
