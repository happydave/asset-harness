#!/usr/bin/env python3
"""MoGe's real step on the card, with its last product checked against the CPU (WI 3334).

    cd /opt/comfyui && python /opt/lane/moge_step.py MODEL IMAGE SIDE[,SIDE...] [--site-packages DIR] [--check] [--COMFYUI-FLAG ...]

Loads MODEL, a file, as `LoadMoGeModel` does, and infers IMAGE at each square SIDE, twice, with the settings of
run_moge.py. The points come from depth and intrinsics by `geometry.depth_map_to_point_map`; that call's inputs and
result are kept on the way through, and the rays it used, points over depth, are compared with the same function's on
the CPU in fp64. The memory it will be given is filled with NaN first. Exit 0: the table is the result. --site-packages DIR runs on
the torch in DIR. --check loads the model on the CPU and stops before any product. Every other `--` argument goes to ComfyUI's parser.
"""
import os
import sys

import repro_batched as B
import repro_gemm_sites as R
import torch


def watch(original, kept, fill=R.fill_free_memory):
    """`original`, with the free memory filled before each call, and its inputs and result kept on the CPU."""
    def call(depth, intrinsics):
        if not fill(depth.device.type, 3 * depth.numel(), depth.dtype):
            sys.exit("new tensors do not come from the memory filled with NaN")
        points = original(depth, intrinsics)
        kept.append((depth.cpu(), intrinsics.cpu(), points.cpu()))
        return points
    return call


def verdict(original, depth, intrinsics, points):
    deep = depth.double()
    want = R.by_rows(original(torch.ones_like(deep), intrinsics.double()))
    return R.judge(R.by_rows(points.double() / deep[..., None]), want, R.TOLERANCE[torch.float32])


def main():
    args, _ = R.start(__file__)
    checking = "--check" in args
    plain = [a for a in args if not a.startswith("--")]
    sys.argv += [a for a in args if a.startswith("--") and a != "--check"] + ["--cpu"] * checking
    model_path, image_path, sides = plain[0], plain[1], [int(side) for side in plain[2].split(",")]
    sys.path.insert(0, os.getcwd())
    import comfy.options
    comfy.options.enable_args_parsing()
    import comfy.ldm.moge.model as moge
    import comfy.utils
    import numpy as np
    from PIL import Image

    B.say("device", "cpu" if checking else torch.cuda.get_device_name(0))
    original, kept = moge.depth_map_to_point_map, []
    moge.depth_map_to_point_map = watch(original, kept)
    model = moge.MoGeModel(comfy.utils.load_torch_file(model_path, safe_load=True))
    B.say("model", os.path.basename(model_path), model.version, B.name(model.dtype))
    B.say("side", "run", "pixels", "precision", "wrong rows", "first wrong", "not finite", "largest error",
          "depth as in run 1", "points as in run 1")
    with Image.open(image_path) as opened:
        picture = opened.convert("RGB")
    if checking:
        B.say("finished the check", *picture.size)
        return
    for side in sides:
        sized = picture if picture.size == (side, side) else picture.resize((side, side), Image.LANCZOS)
        pixels = torch.from_numpy(np.asarray(sized).copy()).float().div(255).movedim(-1, 0)[None]
        kept.clear()
        for run in (1, 2):
            with torch.inference_mode():
                model.infer(pixels, resolution_level=9, fov_x=None, force_projection=True, apply_mask=True)
            if len(kept) != run:
                sys.exit(f"the projection was called {len(kept)} times in {run} runs")
            depth, intrinsics, points = kept[-1]
            B.say(side, run, depth.numel(), B.name(points.dtype), *verdict(original, depth, intrinsics, points),
                  *("yes" if torch.equal(kept[0][i], kept[-1][i]) else "no" for i in (0, 2)))
    B.say("finished")


if __name__ == "__main__":
    main()
