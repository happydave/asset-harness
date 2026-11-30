"""WI 2839 spike: posed start stills with Z-Image Turbo, WI 2789's performer prompt with the pose changed.

    stills.py --pose fight|guard --seed S --out DIR [--server http://127.0.0.1:7124]

gen.py's z_image graph, imported unchanged, at 768x1344; saved with its graph by gen.run.
"""
import argparse
import sys
from pathlib import Path

AH = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(AH / "rigged-avatars/video_fit"))
import gen  # noqa: E402

A_POSE = ("standing upright in a relaxed A-pose, facing the camera, arms held straight and angled about thirty degrees "
          "away from the body, palms facing the thighs, feet hip-width apart and flat on the floor")
POSES = {
    "fight": ("seen in an exact side profile view facing left, standing in a fighting stance: feet planted "
              "shoulder-width apart with the left foot forward, knees slightly bent, the left fist raised in front of "
              "the chin, the right fist chambered at the right hip, both feet flat on the floor"),
    "guard": ("seen in an exact side profile view facing left, standing in a boxing guard stance: feet planted "
              "shoulder-width apart with the left foot forward, knees slightly bent, both fists raised in front of the "
              "face, elbows tucked in, both feet flat on the floor"),
}


def prompt(pose):
    assert A_POSE in gen.PERFORMER
    return gen.PERFORMER.replace(A_POSE, POSES[pose])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pose", choices=sorted(POSES), required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--server", default="http://127.0.0.1:7124")
    a = ap.parse_args()
    g = gen.z_image(prompt(a.pose), a.seed)
    g["10"]["inputs"]["filename_prefix"] = f"wi2839/still_{a.pose}"
    gen.run(a.server, g, a.out, f"still_{a.pose}_s{a.seed}")


if __name__ == "__main__":
    main()
