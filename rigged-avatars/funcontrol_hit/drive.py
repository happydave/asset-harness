"""WI 2850 spike: one Wan2.2 Fun-A14B-Control clip per call, driven by a control_render skeleton video, no LoRA.

    drive.py --cell chest --seed 1 --out DIR [--server http://127.0.0.1:7124]

The graph is funcontrol_check.py's (WI 2790) with both LoraLoaderModelOnly nodes removed and WI 2839's set C sampling:
cfg 3.5, euler/simple, shift 5, 20 steps with the high-noise expert on steps 0-7, 480x832, 33 frames. The reference
image and control videos are read from the server's input folder under wi2850/. gen.run (video_fit) queues it, waits
on its history entry, fetches the frames and writes DIR/<tag>.run.json.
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

CLIP = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
VAE = "wan_2.1_vae.safetensors"
HIGH = "wan2.2_fun_control_high_noise_14B_fp8_scaled.safetensors"
LOW = "wan2.2_fun_control_low_noise_14B_fp8_scaled.safetensors"
REF = "wi2850/guard_s4.png"
TAIL = " Side view, full body in frame, the camera is completely static, plain flat green background, even lighting."
# Each prompt says what its control does (WI 2839's C4 asked for a backward recoil; these controls do otherwise).
PROMPTS = {
    "chest": "The fighter in a boxing guard is struck hard in the stomach, drops the guard and doubles over forward, "
             "then straightens up." + TAIL,
    "head": "The fighter in a boxing guard is struck hard on the head, drops the guard, and the head jerks forward and "
            "down, then comes back up." + TAIL,
    "knock": "The fighter in a boxing guard is struck hard and knocked off their feet, thrown backward and landing flat "
             "on the ground." + TAIL,
}
# WI 2839's C4 negative: Wan's default negative plus ours.
NEGATIVE = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，丑陋的，"
            "残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，"
            "三条腿，背景人很多，倒着走, camera movement, camera pan, zoom, cut, scene change, extra person, "
            "background change, shadow, floor texture")
# cell -> (prompt key, control video in the input folder)
CELLS = {
    "chest": ("chest", "wi2850/chest.mp4"),
    "head": ("head", "wi2850/head.mp4"),
    "knock": ("knock", "wi2850/knock.mp4"),
    "static": ("chest", "wi2850/static.mp4"),
}
BANNED = ("lora", "pose", "dwpose", "openpose", "preprocessor")


def graph(cell, seed, tag, frames=33, width=480, height=832, steps=20, high_steps=8, cfg=3.5):
    pk, control = CELLS[cell]
    g = {
        "1": {"class_type": "CLIPLoader", "inputs": {"clip_name": CLIP, "type": "wan", "device": "default"}},
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": PROMPTS[pk]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": NEGATIVE}},
        "10": {"class_type": "UNETLoader", "inputs": {"unet_name": HIGH, "weight_dtype": "default"}},
        "20": {"class_type": "UNETLoader", "inputs": {"unet_name": LOW, "weight_dtype": "default"}},
        "12": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["10", 0], "shift": 5.0}},
        "22": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["20", 0], "shift": 5.0}},
        "5": {"class_type": "LoadImage", "inputs": {"image": REF}},
        "6": {"class_type": "LoadVideo", "inputs": {"file": control}},
        "61": {"class_type": "GetVideoComponents", "inputs": {"video": ["6", 0]}},
        "30": {"class_type": "Wan22FunControlToVideo",
               "inputs": {"positive": ["3", 0], "negative": ["4", 0], "vae": ["2", 0], "width": width,
                          "height": height, "length": frames, "batch_size": 1, "ref_image": ["5", 0],
                          "control_video": ["61", 0]}},
    }
    ks = {"noise_seed": seed, "steps": steps, "cfg": cfg, "sampler_name": "euler", "scheduler": "simple",
          "positive": ["30", 0], "negative": ["30", 1]}
    g["40"] = {"class_type": "KSamplerAdvanced", "inputs": {**ks, "model": ["12", 0], "add_noise": "enable",
               "latent_image": ["30", 2], "start_at_step": 0, "end_at_step": high_steps,
               "return_with_leftover_noise": "enable"}}
    g["41"] = {"class_type": "KSamplerAdvanced", "inputs": {**ks, "model": ["22", 0], "add_noise": "disable",
               "latent_image": ["40", 0], "start_at_step": high_steps, "end_at_step": steps,
               "return_with_leftover_noise": "disable"}}
    g["50"] = {"class_type": "VAEDecode", "inputs": {"samples": ["41", 0], "vae": ["2", 0]}}
    g["52"] = {"class_type": "SaveImage", "inputs": {"images": ["50", 0], "filename_prefix": f"wi2850/{tag}"}}
    return g


def refused(g):
    """Class names in the graph that hold a banned word (a LoRA or a pose estimator); empty when none."""
    return sorted({n["class_type"] for n in g.values() if any(w in n["class_type"].lower() for w in BANNED)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cell", required=True, choices=sorted(CELLS))
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--server", default="http://127.0.0.1:7124")
    ap.add_argument("--dry", action="store_true", help="print the graph and its check, queue nothing")
    a = ap.parse_args()
    tag = f"{a.cell}_s{a.seed}"
    g = graph(a.cell, a.seed, tag)
    bad = refused(g)
    if bad:
        raise SystemExit(f"graph holds banned nodes: {bad}")
    if a.dry:
        print(json.dumps(g, indent=1, ensure_ascii=False))
        return
    gen.run(a.server, g, a.out, tag)


if __name__ == "__main__":
    main()
