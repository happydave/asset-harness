"""WI 2850 spike: how closely a generated clip's figure follows its control, over the control's motion window.

    follow.py GEN_DIR TAG STAGE_DIR [--json OUT.json] [--pre 9]

GEN_DIR holds the generated frames TAG_*.png (green key); STAGE_DIR is compose.py's stage (mannequin/ on magenta). For a
negative control, pass the stage of the clip it stands against. Both masks come from wan_action/measure.py's
figure_mask, and both sequences must hold 33 frames. Per frame i:
- follow f[i]: IoU of the generated mask with the control mannequin's mask;
- self-motion: 1 - IoU of each mask with its own frame pre-1, for the clip (sg) and the control (sc).
The window W is the frames i >= pre where sc[i] > 0.1. Reported:
- follow_pre, the mean f over the held pose; follow_w, the mean f over W;
- null_w, what a clip frozen in its held pose would score over W: mean over W of IoU(ctl[pre-1], ctl[i]) x follow_pre;
- self_ctl_peak at the control's peak frame, and self_gen_max, the clip's largest self-motion in [peak-2, peak+4], with
  its frame.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "wan_action"))
from measure import figure_mask  # noqa: E402

FRAMES = 33


def masks(paths, key):
    return [figure_mask(np.asarray(Image.open(p).convert("RGB")).astype(np.int16), key) for p in paths]


def iou(a, b):
    u = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / u) if u else 1.0


def follow(gen, ctl, pre):
    n = len(gen)
    f = [iou(gen[i], ctl[i]) for i in range(n)]
    sg = [1 - iou(gen[i], gen[pre - 1]) for i in range(n)]
    sc = [1 - iou(ctl[i], ctl[pre - 1]) for i in range(n)]
    w = [i for i in range(pre, n) if sc[i] > 0.1]
    fp = float(np.mean(f[:pre]))
    peak = int(np.argmax(sc))
    lo, hi = max(pre, peak - 2), min(n, peak + 5)
    gk = lo + int(np.argmax(sg[lo:hi]))
    return {"frames": n, "window": w, "follow": [round(x, 3) for x in f], "self_gen": [round(x, 3) for x in sg],
            "self_ctl": [round(x, 3) for x in sc], "follow_pre": round(fp, 3),
            "follow_w": round(float(np.mean([f[i] for i in w])), 3) if w else None,
            "null_w": round(float(np.mean([(1 - sc[i]) * fp for i in w])), 3) if w else None,
            "ctl_peak_frame": peak, "self_ctl_peak": round(sc[peak], 3),
            "self_gen_max": round(sg[gk], 3), "self_gen_max_frame": gk}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gen", type=Path)
    ap.add_argument("tag")
    ap.add_argument("stage", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--pre", type=int, default=9)
    a = ap.parse_args()
    gp = sorted(a.gen.glob(f"{a.tag}_*.png"))
    cp = sorted((a.stage / "mannequin").glob("f_*.png"))
    if len(gp) != FRAMES or len(cp) != FRAMES:
        raise SystemExit(f"need {FRAMES} frames each: {len(gp)} generated ({a.tag}), {len(cp)} control")
    r = follow(masks(gp, "green"), masks(cp, "magenta"), a.pre)
    r.update({"gen": str(a.gen), "tag": a.tag, "stage": str(a.stage)})
    if a.json:
        a.json.write_text(json.dumps(r, indent=1))
    print(json.dumps({k: r[k] for k in ("tag", "follow_pre", "follow_w", "null_w", "ctl_peak_frame", "self_ctl_peak",
                                        "self_gen_max", "self_gen_max_frame")}))


if __name__ == "__main__":
    main()
