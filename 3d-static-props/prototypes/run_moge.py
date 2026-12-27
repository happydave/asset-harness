#!/usr/bin/env python3
"""MoGe (MIT) monocular-geometry test: single image -> 2.5D relief mesh -> glTF (.glb).

Already installed on ai2. Graph: LoadMoGeModel -> MoGeInference -> MoGePointMapToMesh -> SaveGLB.
Single-view (camera-facing) geometry — good for terrain/backdrops, not closed objects. Reuses the
HTTP helpers from run_hunyuan3d.py. An image of more than 2^19 pixels is refused: see `too_large`.
"""
import argparse
import os
from pathlib import Path

from PIL import Image

from run_hunyuan3d import download, queue, upload_image, wait

MODEL = "moge_2_vitl_normal_fp16.safetensors"
MOST_PIXELS = 524_288


def too_large(width: int, height: int, other_card: bool = False) -> str | None:
    """Why an image of this size cannot be made into a relief, or None."""
    if width * height > MOST_PIXELS and not other_card:
        return (f"{width} x {height} is {width * height} pixels. Past {MOST_PIXELS}, ai2's card leaves the relief's points "
                "unwritten (3d-static-props/findings/2026-12-19-large-products-in-ai2-lanes.md). Make the image smaller: "
                "724 x 724 fits. Or add --other-card if the server is not on that card.")
    return None


def build_graph(image_name: str, prefix: str) -> dict:
    return {
        "1": {"class_type": "LoadMoGeModel", "inputs": {"model_name": MODEL}},
        "2": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "3": {"class_type": "MoGeInference",
              "inputs": {"moge_model": ["1", 0], "image": ["2", 0], "resolution_level": 9,
                         "fov_x_degrees": 0.0, "batch_size": 4, "force_projection": True,
                         "apply_mask": True}},
        "4": {"class_type": "MoGePointMapToMesh",
              "inputs": {"moge_geometry": ["3", 0], "batch_index": 0, "decimation": 1,
                         "discontinuity_threshold": 0.04, "texture": True}},
        "5": {"class_type": "SaveGLB", "inputs": {"mesh": ["4", 0], "filename_prefix": prefix}},
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default=os.environ.get("COMFYUI_SERVER", "http://127.0.0.1:8188"))
    ap.add_argument("--image", required=True)
    ap.add_argument("--name", default="moge")
    ap.add_argument("--out", default="outputs")
    ap.add_argument("--other-card", action="store_true",
                    help="the server does not run on ai2's R9700; --server alone does not lift the limit, as a tunnel hides the host")
    args = ap.parse_args()
    with Image.open(args.image) as image:
        if why := too_large(*image.size, args.other_card):
            ap.error(why)
    server = args.server.rstrip("/")
    name = upload_image(server, Path(args.image))
    graph = build_graph(name, f"asset_harness/{args.name}")
    print(f"queueing MoGe for {name} ...")
    pid = queue(server, graph)
    print(f"prompt_id={pid}; waiting ...")
    hist = wait(server, pid)
    print("status:", hist.get("status", {}).get("status_str"))
    saved = download(server, hist, Path(args.out))
    print(f"downloaded {len(saved)} file(s): {[p.name for p in saved]}")
    if not saved:
        print("messages:", hist.get("status", {}).get("messages"))


if __name__ == "__main__":
    main()
