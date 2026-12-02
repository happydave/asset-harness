#!/usr/bin/env python3
"""WI 2882 route (1)/(2): Qwen-Image-Edit-2511 with two pictures, against the wi2882 container (WI 2784's graph and
driver, a2784.py beside this file, unchanged).

  a2882.py --dir ~/wi2882 [--route 1|2] [--seeds 1,2] [--only PREFIX]

Picture 1 is input/still_<dir>.png (route 1, the mannequin) or input/col_<dir>.png (route 2, the coloured figure);
Picture 2 is input/anchor_ref.png (WI 2784's A_left_s2). Records in DIR/runs, images in DIR/out/<name>/; a job whose
record exists is skipped. a2784.run refuses LoRA and pose-estimator nodes.
"""
import argparse
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a2784 as A  # noqa: E402

PROMPT = ("Picture 1 is a grey mannequin. Picture 2 is a character. Dress the mannequin in Picture 1 as exactly the "
          "character in Picture 2: the same round steel helmet and brown plume, the same blue cowl over the chainmail, "
          "the same brown belt, tan trousers and brown boots, and the same round shield on the back. Change nothing "
          "about the character's design. Keep the exact pose, body proportions, camera angle and framing of Picture 1. "
          "Keep the flat, uniform magenta background. Hand-painted 2D game character art, bold clean outlines, flat "
          "even lighting, no shadow on the ground.")


def edit2(picture1, seed, name):
    g = copy.deepcopy(A.qwen_edit(picture1, seed, name))
    g["14"] = {"class_type": "LoadImage", "inputs": {"image": "anchor_ref.png"}}
    g["8"]["inputs"]["prompt"] = PROMPT
    g["8"]["inputs"]["image2"] = ["14", 0]
    g["9"]["inputs"]["image2"] = ["14", 0]              # the negative carries the same pictures, as the template wires it
    g["13"]["inputs"]["filename_prefix"] = f"wi2882/{name}"
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--route", default="1", choices=["1", "2"])
    ap.add_argument("--seeds", default="1,2")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    d = Path(a.dir).expanduser()
    (d / "runs").mkdir(exist_ok=True)
    for seed in (int(s) for s in a.seeds.split(",")):
        for di in A.DIRS:
            name = f"R{a.route}_{di}_s{seed}"
            if not name.startswith(a.only) or (d / "runs" / f"{name}.run.json").exists():
                continue
            pic1 = f"still_{di}.png" if a.route == "1" else f"col_{di}.png"
            A.run(d, name, edit2(pic1, seed, name),
                  {"route": a.route, "dir": di, "seed": seed, "picture1": pic1, "picture2": "anchor_ref.png",
                   "prompt": PROMPT})
    print("plan done", flush=True)


if __name__ == "__main__":
    main()
