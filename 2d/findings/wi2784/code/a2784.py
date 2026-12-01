#!/usr/bin/env python3
"""WI 2784 arms (a) and (c): Qwen-Image-Edit-2511 anchors and Wan-Animate-2 clips against the wi2784 container.

  a2784.py --dir ~/wi2784 anchors [--only PREFIX]
  a2784.py --dir ~/wi2784 animate --cells c0 [--ref NAME.png] [--only PREFIX]

Each job writes runs/<name>.run.json (graph, prompt id, ComfyUI's execution timestamps, cached nodes) and copies its
images to out/<name>/. A job whose record exists is skipped, so a rerun resumes. Every graph is refused if it holds a
LoRA loader or a pose-estimator node. Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
import urllib.request
import uuid
from pathlib import Path

SERVER = "http://127.0.0.1:7124"
DIRS = ["down", "down_left", "left", "up_left", "up", "up_right", "right", "down_right"]
REFUSED = ("lora", "pose", "dwpose", "openpose", "dwprocessor", "preprocessor", "yolo", "sam2", "segmentanything", "rmbg", "birefnet",
           "cotracker")
ALLOWED = {"WanAnimate2ToVideo", "WanAnimate2Cache"}

CHARACTER = ("a stylised cartoon adventurer: a round steel helmet with a short plume, a blue tunic over chainmail, "
             "a brown leather belt and boots, tan trousers, a small round shield on the back")
EDIT_PROMPT = (f"Dress the grey mannequin as {CHARACTER}. Keep the exact pose, body proportions, camera angle and "
               "framing of the mannequin. Keep the flat, uniform magenta background. Hand-painted 2D game character "
               "art, bold clean outlines, flat even lighting, no shadow on the ground.")

ANIM_POSITIVE = (f"Character appearance description: {CHARACTER}, hand-painted 2D game character art with bold clean "
                 "outlines.\nBackground description: a flat, uniform magenta background, no floor, no shadow, nothing "
                 "else.")
ANIM_NEGATIVE = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，"
                 "丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，静止不动的画面，"
                 "杂乱的背景，三条腿，背景人很多，倒着走")
POSE_PROMPT = {"walk": "a grey mannequin walking on the spot", "punch": "a grey mannequin throwing a punch"}


def check(graph: dict) -> None:
    for nid, node in graph.items():
        ct = node["class_type"]
        if ct in ALLOWED:
            continue
        low = ct.lower()
        bad = [w for w in REFUSED if w in low]
        if bad:
            raise SystemExit(f"refused: node {nid} {ct} matches {bad}")


def qwen_edit(image: str, seed: int, name: str, w: int = 480, h: int = 832) -> dict:
    """WI 1599's arm A graph (template image_qwen_image_edit_2511_int8) without its LoRA node."""
    return {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": "qwen_image_edit_2511_int8_convrot.safetensors", "weight_dtype": "default"}},
        "5": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image",
                         "device": "default"}},
        "6": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
        "7": {"class_type": "LoadImage", "inputs": {"image": image}},
        "8": {"class_type": "TextEncodeQwenImageEditPlus",
              "inputs": {"clip": ["5", 0], "prompt": EDIT_PROMPT, "vae": ["6", 0], "image1": ["7", 0]}},
        "9": {"class_type": "TextEncodeQwenImageEditPlus",
              "inputs": {"clip": ["5", 0], "prompt": "", "vae": ["6", 0], "image1": ["7", 0]}},
        "10": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "3": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.1}},
        "4": {"class_type": "CFGNorm", "inputs": {"model": ["3", 0], "strength": 1.0, "pre_cfg": False}},
        "11": {"class_type": "KSampler",
               "inputs": {"model": ["4", 0], "seed": seed, "steps": 40, "cfg": 4.0, "sampler_name": "euler",
                          "scheduler": "simple", "positive": ["8", 0], "negative": ["9", 0],
                          "latent_image": ["10", 0], "denoise": 1.0}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["6", 0]}},
        "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": f"wi2784/{name}"}},
    }


def animate(ref: str, video: str, motion: str, length: int, seed: int, name: str, model: str = "distill",
            w: int = 480, h: int = 832) -> dict:
    """The Comfy distilled template's Motion Transfer subgraph, flattened: no LoRA, no context windows (one 81-frame
    fragment), no loop, the cache on the CPU."""
    unet = {"distill": "wan_animate_2_distill_bf16.safetensors", "base": "wan_animate_2_bf16.safetensors"}[model]
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "2": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 5.0}},
        "3": {"class_type": "WanAnimate2Cache", "inputs": {"model": ["2", 0], "device": "cpu", "dtype": "default"}},
        "4": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["4", 0], "text": ANIM_POSITIVE}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["4", 0], "text": ANIM_NEGATIVE}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["4", 0], "text": POSE_PROMPT[motion]}},
        "8": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": "clip_vision_h.safetensors"}},
        "9": {"class_type": "VAELoader", "inputs": {"vae_name": "Wan2_1_VAE_bf16.safetensors"}},
        "10": {"class_type": "LoadImage", "inputs": {"image": ref}},
        "11": {"class_type": "LoadVideo", "inputs": {"file": video}},
        "12": {"class_type": "GetVideoComponents", "inputs": {"video": ["11", 0]}},
        "13": {"class_type": "CLIPVisionEncode", "inputs": {"clip_vision": ["8", 0], "image": ["10", 0], "crop": "none"}},
        "14": {"class_type": "ImageFromBatch", "inputs": {"image": ["12", 0], "batch_index": 0, "length": 1}},
        "15": {"class_type": "CLIPVisionEncode", "inputs": {"clip_vision": ["8", 0], "image": ["14", 0], "crop": "none"}},
        "16": {"class_type": "WanAnimate2ToVideo",
               "inputs": {"positive": ["5", 0], "negative": ["6", 0], "vae": ["9", 0], "width": w, "height": h,
                          "length": length, "batch_size": 1, "reference_image": ["10", 0], "pose_video": ["12", 0],
                          "clip_vision_output": ["13", 0], "positive_pose": ["7", 0],
                          "clip_vision_output_pose": ["15", 0], "video_frame_offset": 0, "pose_strength": 1.0,
                          "pose_start_percent": 0.0, "pose_end_percent": 1.0, "reference_image_strength": 1.0}},
        "17": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "lcm"}},
        "18": {"class_type": "BasicScheduler", "inputs": {"model": ["3", 0], "scheduler": "simple", "steps": 10,
                                                          "denoise": 1.0}},
        "19": {"class_type": "SamplerCustom",
               "inputs": {"model": ["3", 0], "add_noise": True, "noise_seed": seed, "cfg": 1.0,
                          "positive": ["16", 0], "negative": ["16", 1], "sampler": ["17", 0], "sigmas": ["18", 0],
                          "latent_image": ["16", 2]}},
        "20": {"class_type": "TrimVideoLatent", "inputs": {"samples": ["19", 0], "trim_amount": ["16", 3]}},
        "21": {"class_type": "VAEDecode", "inputs": {"samples": ["20", 0], "vae": ["9", 0]}},
        "22": {"class_type": "SaveImage", "inputs": {"images": ["21", 0], "filename_prefix": f"wi2784/{name}/f"}},
    }


def post(path, body):
    req = urllib.request.Request(SERVER + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"queue rejected: {e.read().decode()[:3000]}")


def get(path):
    with urllib.request.urlopen(SERVER + path, timeout=60) as r:
        return json.loads(r.read())


def run(d: Path, name: str, graph: dict, meta: dict) -> None:
    check(graph)
    pid = post("/prompt", {"prompt": graph, "client_id": uuid.uuid4().hex})["prompt_id"]
    t0 = time.time()
    while True:
        h = get(f"/history/{pid}")
        st = h.get(pid, {}).get("status", {})
        if st.get("completed") is not None and (st.get("completed") or st.get("status_str") == "error"):
            break
        if time.time() - t0 > 3 * 3600:
            raise SystemExit(f"{name}: no result after 3 h")
        time.sleep(5)
    entry = h[pid]
    msgs = {m[0]: m[1] for m in st.get("messages", [])}
    start = msgs.get("execution_start", {}).get("timestamp")
    end = msgs.get("execution_success", {}).get("timestamp")
    images = [im for node in entry.get("outputs", {}).values() for im in node.get("images", [])]
    od = d / "out" / name
    od.mkdir(parents=True, exist_ok=True)
    for im in images:
        shutil.copyfile(d / "output" / im["subfolder"] / im["filename"], od / im["filename"])
    rec = {"name": name, "prompt_id": pid, "graph": graph, "meta": meta, "status": st.get("status_str"),
           "exec_seconds": (end - start) / 1000 if start and end else None, "client_seconds": round(time.time() - t0, 1),
           "cached_nodes": msgs.get("execution_cached", {}).get("nodes"), "images": len(images),
           "messages": st.get("messages"), "finished": time.strftime("%FT%T%z")}
    (d / "runs" / f"{name}.run.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    print(f"{time.strftime('%FT%T')} {name} status={rec['status']} exec={rec['exec_seconds']} images={len(images)}",
          flush=True)
    if rec["status"] == "error":
        raise SystemExit(f"{name}: ComfyUI error")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("what", choices=["anchors", "animate"])
    ap.add_argument("--cells", default="c0")
    ap.add_argument("--ref", default="anchor_left.png", help="reference image in input/, for animate")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    d = Path(a.dir).expanduser()
    (d / "runs").mkdir(exist_ok=True)
    jobs = []
    if a.what == "anchors":
        for seed in (1, 2):
            for di in DIRS:
                n = f"A_{di}_s{seed}"
                jobs.append((n, qwen_edit(f"still_{di}.png", seed, n), {"dir": di, "seed": seed, "prompt": EDIT_PROMPT}))
    else:
        for c in a.cells.split(","):
            if c == "c0":
                specs = [("left", "walk", 33)]
            elif c == "c1":
                specs = [("left", "walk", 81), ("left", "punch", 33)]
            elif c == "c8walk":
                specs = [(di, "walk", 81) for di in DIRS if di != "left"]
            elif c == "c8punch":
                specs = [(di, "punch", 33) for di in DIRS if di != "left"]
            else:
                raise SystemExit(f"unknown cell {c}")
            for di, motion, length in specs:
                n = f"{c}_{motion}_{di}_{length}f"
                ref = a.ref if c in ("c0", "c1") else f"anchor_{di}.png"
                video = f"drive_{motion}_{di}.mp4"
                jobs.append((n, animate(ref, video, motion, length, 1, n),
                             {"cell": c, "dir": di, "motion": motion, "length": length, "ref": ref, "video": video,
                              "seed": 1, "positive": ANIM_POSITIVE, "pose_prompt": POSE_PROMPT[motion]}))
    for n, g, meta in jobs:
        if not n.startswith(a.only) or (d / "runs" / f"{n}.run.json").exists():
            continue
        run(d, n, g, meta)
    print(f"{time.strftime('%FT%T')} plan done", flush=True)


if __name__ == "__main__":
    main()
