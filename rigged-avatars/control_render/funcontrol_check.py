#!/usr/bin/env python3
"""Fun-Control acceptance for the skeleton pass: Wan2.2-Fun-A14B-Control driven by our skeleton video, no pose estimator.

The graph follows cinematic-engine `tools/restyle_video.py`'s "fun" arm (WI 2579): two-stage, the 4-step lightx2v
LoRAs, cfg 1, shift 5, euler. Inputs live under `wi2790/` in the server's input folder and outputs under a `wi2790/`
prefix, so WI 2579's files are untouched.

    funcontrol_check.py prepare --render OUT/down --stage DIR      # skeleton.mp4 (ffmpeg, on ai) + mannequin_still.png
    funcontrol_check.py graph --out graph.json                       # the API graph, checked pose-free
    funcontrol_check.py run --server http://127.0.0.1:7124 --out DIR # queue it, wait on /history, fetch the frames

`prepare` writes to a local stage folder; copying it to `~/wi2579/input/wi2790/` on ai2 and starting the container
happen under the owner's GPU claim, by the ops persona's playbooks. Start the container with
`tools/comfyui-container/funcontrol_container.sh`, copied to `~/wi2579/comfyui-container/` on ai2 and run by
`~/wi2579/launch.sh`; it probes the GPU first, and starts nothing when the probe fails or an old container still runs.
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

CLIP = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
VAE = "wan_2.1_vae.safetensors"
HIGH = "wan2.2_fun_control_high_noise_14B_fp8_scaled.safetensors"
LOW = "wan2.2_fun_control_low_noise_14B_fp8_scaled.safetensors"
LORA_HIGH = "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"
LORA_LOW = "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"
PROMPT = ("A grey robot mannequin walking in place, facing the viewer, smooth steady walk cycle, static camera, "
          "plain flat magenta background")
NEGATIVE = "blurry, low quality, flickering, distorted, deformed, jpeg artifacts, text, watermark"
POSE_WORDS = ("Pose", "DWPose", "OpenPose", "Preprocessor")
FPS = 16


def pose_free(graph):
    """(True, []) when no node's class name contains a pose-estimator word; else (False, the offending classes)."""
    bad = sorted({n["class_type"] for n in graph.values() if any(w.lower() in n["class_type"].lower() for w in POSE_WORDS)})
    return not bad, bad


def graph(width=832, height=480, frames=81, seed=2790, prompt=PROMPT):
    g = {
        "1": {"class_type": "CLIPLoader", "inputs": {"clip_name": CLIP, "type": "wan", "device": "default"}},
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": prompt}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": NEGATIVE}},
        "10": {"class_type": "UNETLoader", "inputs": {"unet_name": HIGH, "weight_dtype": "default"}},
        "20": {"class_type": "UNETLoader", "inputs": {"unet_name": LOW, "weight_dtype": "default"}},
        "11": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["10", 0], "lora_name": LORA_HIGH, "strength_model": 1.0}},
        "21": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["20", 0], "lora_name": LORA_LOW, "strength_model": 1.0}},
        "12": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["11", 0], "shift": 5.0}},
        "22": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["21", 0], "shift": 5.0}},
        "5": {"class_type": "LoadImage", "inputs": {"image": "wi2790/mannequin_still.png"}},
        "6": {"class_type": "LoadVideo", "inputs": {"file": "wi2790/skeleton.mp4"}},
        "61": {"class_type": "GetVideoComponents", "inputs": {"video": ["6", 0]}},
    }
    g["30"] = {"class_type": "Wan22FunControlToVideo",
               "inputs": {"positive": ["3", 0], "negative": ["4", 0], "vae": ["2", 0], "width": width, "height": height,
                          "length": frames, "batch_size": 1, "ref_image": ["5", 0], "control_video": ["61", 0]}}
    ks = {"noise_seed": seed, "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
          "positive": ["30", 0], "negative": ["30", 1]}
    g["40"] = {"class_type": "KSamplerAdvanced", "inputs": {**ks, "model": ["12", 0], "add_noise": "enable",
               "latent_image": ["30", 2], "start_at_step": 0, "end_at_step": 2, "return_with_leftover_noise": "enable"}}
    g["41"] = {"class_type": "KSamplerAdvanced", "inputs": {**ks, "model": ["22", 0], "add_noise": "disable",
               "latent_image": ["40", 0], "start_at_step": 2, "end_at_step": 4, "return_with_leftover_noise": "disable"}}
    g["50"] = {"class_type": "VAEDecode", "inputs": {"samples": ["41", 0], "vae": ["2", 0]}}
    g["51"] = {"class_type": "SaveImage", "inputs": {"images": ["50", 0], "filename_prefix": f"wi2790/fun_{seed}"}}
    return g


def prepare(a):
    render, stage = Path(a.render), Path(a.stage)
    stage.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(render / "skeleton" / "f_%04d.png"),
                    "-frames:v", str(a.frames), "-c:v", "libx264", "-crf", "8", "-pix_fmt", "yuv420p", str(stage / "skeleton.mp4")],
                   check=True)
    shutil.copy(render / "still" / "mannequin.png", stage / "mannequin_still.png")
    print(f"staged skeleton.mp4 and mannequin_still.png in {stage}")


def _get(server, path):
    with urllib.request.urlopen(f"{server.rstrip('/')}{path}", timeout=60) as r:
        return r.read()


def run(a):
    g = graph(a.width, a.height, a.frames, a.seed)
    ok, bad = pose_free(g)
    if not ok:
        raise SystemExit(f"graph holds pose-estimator nodes: {bad}")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    (out / "graph.json").write_text(json.dumps(g, indent=1))
    body = json.dumps({"prompt": g, "client_id": uuid.uuid4().hex}).encode()
    req = urllib.request.Request(f"{a.server.rstrip('/')}/prompt", data=body, headers={"Content-Type": "application/json"})
    pid = json.loads(urllib.request.urlopen(req, timeout=60).read())["prompt_id"]
    print("queued", pid, flush=True)
    while True:                                      # wait on the server's terminal state, not a wall-clock cap
        hist = json.loads(_get(a.server, f"/history/{pid}"))
        if pid in hist:
            break
        time.sleep(15)
    items = hist[pid]["outputs"]["51"]["images"]
    for i, it in enumerate(items):
        q = urllib.parse.urlencode({"filename": it["filename"], "subfolder": it.get("subfolder", ""), "type": it.get("type", "output")})
        (out / f"frame_{i:04d}.png").write_bytes(_get(a.server, f"/view?{q}"))
    print("fetched", len(items), "frames to", out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare"); p.add_argument("--render", required=True); p.add_argument("--stage", required=True)
    p.add_argument("--frames", type=int, default=81)
    g_ = sub.add_parser("graph"); g_.add_argument("--out", required=True)
    r = sub.add_parser("run"); r.add_argument("--server", default="http://127.0.0.1:7124"); r.add_argument("--out", required=True)
    for s in (g_, r):
        s.add_argument("--width", type=int, default=832); s.add_argument("--height", type=int, default=480)
        s.add_argument("--frames", type=int, default=81); s.add_argument("--seed", type=int, default=2790)
    a = ap.parse_args()
    if a.cmd == "prepare":
        prepare(a)
    elif a.cmd == "graph":
        g = graph(a.width, a.height, a.frames, a.seed); ok, bad = pose_free(g)
        Path(a.out).write_text(json.dumps(g, indent=1))
        print("pose-free" if ok else f"POSE NODES: {bad}"); sys.exit(0 if ok else 1)
    else:
        run(a)


if __name__ == "__main__":
    main()
