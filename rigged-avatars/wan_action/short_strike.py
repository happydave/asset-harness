"""WI 2851 spike: one Wan2.2 I2V clip per call, from WI 2839's recorded graph for a cell and seed with only the length
changed.

    short_strike.py --cell C1 --seed 1 --frames 33 --image fight_s2.png --records RUNS --out DIR [--server URL]

RUNS holds WI 2839's <cell>_s<seed>.run.json (findings/runs). The graph is taken whole from it; the length of
WanImageToVideo (node 30), the uploaded image name (node 5) and the output prefix (node 52) are the only edits.
gen.run saves the graph and ComfyUI's status in DIR/<tag>.run.json beside the PNG frames.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in (HERE.parent / "video_fit", HERE):
    if (p / "gen.py").exists():
        sys.path.insert(0, str(p))
        break
import gen  # noqa: E402


def build(record, frames, image_name, tag):
    g = json.loads(json.dumps(record["graph"]))
    assert g["30"]["class_type"] == "WanImageToVideo", g["30"]["class_type"]
    assert (frames - 1) % 4 == 0, frames
    g["30"]["inputs"]["length"] = frames
    g["5"]["inputs"]["image"] = image_name
    g["52"]["inputs"]["filename_prefix"] = f"wi2851/{tag}"
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cell", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--image", type=Path, required=True)
    ap.add_argument("--records", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--server", default="http://127.0.0.1:7124")
    a = ap.parse_args()
    src = a.records / f"{a.cell}_s{a.seed}.run.json"
    record = json.loads(src.read_text())
    tag = f"{a.cell}_f{a.frames}_s{a.seed}"
    name = gen.upload(a.server, a.image)
    g = build(record, a.frames, name, tag)
    a.out.mkdir(parents=True, exist_ok=True)
    meta = {"cell": a.cell, "seed": a.seed, "frames": a.frames, "image": str(a.image), "from_record": src.name,
            "noise_seed": g["40"]["inputs"]["noise_seed"], "high_steps": g["40"]["inputs"]["end_at_step"],
            "prompt_text": g["3"]["inputs"]["text"], "negative_text": g["4"]["inputs"]["text"]}
    (a.out / f"{tag}.cell.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    gen.run(a.server, g, a.out, tag)


if __name__ == "__main__":
    main()
