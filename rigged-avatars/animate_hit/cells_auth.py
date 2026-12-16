#!/usr/bin/env python3
"""WI 2901's clips over WI 2784's Wan-Animate-2 graph (a2784.animate, unchanged), one named clip per call.

  cells_auth.py --dir DATA CLIP [--collect]     CLIP is <cell>_s<seed>, e.g. hit_auth_s1

DATA is the container's data folder: input/ (anchor_left.png, the drive mp4s), output/; records go to runs/ and frames
to out/<clip>/. The prompt ID is printed and kept in runs/<clip>.submitted.json at submission, so a clip outlives a
client that timed out; --collect writes the record and frames of that prompt without submitting. A clip with a whole
record (success, 33 images) is refused; a failed record is renamed aside.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a2784 as A  # noqa: E402
import cells as C  # noqa: E402

AUTH = ("a grey mannequin in a boxing guard is hit in the head from the front, the head snaps back and it staggers a "
        "step back, the guard falls, then it slumps with its arms down and its head hanging")
# cell: (drive video, pose prompt)
CELLS = {
    "x3b4_chest": ("drive_x3b4_chest.mp4", C.PROMPTS["chest"]),
    "hit_auth": ("drive_hit_auth.mp4", AUTH),
    "static_auth": ("drive_static.mp4", AUTH),
    "hit_auth2": ("drive_hit_auth2.mp4", AUTH),
}


def saved_only(get):
    """History without previews: ComfyUI 0.46.3's LoadVideo lists its input video among the outputs."""
    def wrapped(path):
        h = get(path)
        for entry in h.values():
            if isinstance(entry, dict) and "outputs" in entry:
                for node in entry["outputs"].values():
                    node["images"] = [im for im in node.get("images", []) if im.get("type") == "output"]
        return h
    return wrapped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("clip")
    ap.add_argument("--collect", action="store_true")
    a = ap.parse_args()
    d, name = Path(a.dir).expanduser(), a.clip
    for sub in ("runs", "out"):
        (d / sub).mkdir(exist_ok=True)
    cell, seed = name.rsplit("_s", 1)
    video, prompt = CELLS[cell]
    rec, sent = d / "runs" / f"{name}.run.json", d / "runs" / f"{name}.submitted.json"
    if rec.exists():
        old = json.loads(rec.read_text())
        if old["status"] == "success" and old["images"] == 33:
            raise SystemExit(f"{name}: a whole record exists")
        rec.rename(rec.with_suffix(f".failed-{int(time.time())}.json"))
    A.POSE_PROMPT[cell] = prompt
    g = A.animate("anchor_left.png", video, cell, 33, int(seed), name)
    post = A.post

    def logged_post(path, body):
        r = post(path, body)
        sent.write_text(json.dumps({"reply": r, "body": body}, ensure_ascii=False))
        print(f"{time.strftime('%FT%T')} {name} submitted {r['prompt_id']}", flush=True)
        return r

    def earlier_post(path, body):
        s = json.loads(sent.read_text())
        if s["body"]["prompt"] != body["prompt"]:
            raise SystemExit(f"{name}: the submitted graph differs")
        return s["reply"]

    A.post = earlier_post if a.collect else logged_post
    A.get = saved_only(A.get)
    A.run(d, name, g, {"cell": cell, "seed": int(seed), "ref": "anchor_left.png", "video": video,
                       "positive": A.ANIM_POSITIVE, "pose_prompt": prompt, "collected_later": a.collect})


if __name__ == "__main__":
    main()
