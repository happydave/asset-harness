"""WI 2789 spike: ComfyUI graphs for the performer, its A-pose views and the Wan2.2 clips.

Runs on `ai` against a ComfyUI server reached through an ssh tunnel (default http://127.0.0.1:7124).

  gen.py performer --seed S --out DIR
  gen.py view --image PNG --which front|side --seed S --out DIR
  gen.py clip --image PNG --move walk|run|attack --seed S --out DIR [--frames 49]

Licence lane (spike.md, stage 1): no lightx2v LoRAs and no fal Multiple-Angles LoRA are loaded.
"""
import argparse
import json
import time
import urllib.request
import uuid
from pathlib import Path

KEY_RGB = (0, 255, 0)

PERFORMER = (
    "Full body photograph of one adult person standing upright in a relaxed A-pose, facing the camera, "
    "arms held straight and angled about thirty degrees away from the body, palms facing the thighs, "
    "feet hip-width apart and flat on the floor, the whole body visible from the top of the head to the "
    "soles of the shoes, centred with a small margin. The person wears a skin-tight matte motion-capture "
    "suit with a different bright solid colour on each body segment: orange torso, red upper arms, "
    "yellow forearms, purple gloves, blue thighs, cyan shins, white shoes, a black hood covering the "
    "hair tightly, the face visible. No loose cloth, no accessories, no armour, no hair outside the "
    "hood. Plain flat pure green background, even flat studio lighting, no shadow on the background, "
    "sharp focus.")

VIEWS = {
    "front": ("Show the same person from the front, standing in the same A-pose, arms angled away from "
              "the body. Same body proportions, same suit colours, same hood. Full body from head to "
              "shoes, on the same plain flat pure green background, even flat lighting."),
    "side": ("Turn the camera to show the same person in an exact side profile view, facing left, standing "
             "in the same A-pose, arms angled away from the body. Same body proportions, same suit "
             "colours, same hood. Full body from head to shoes, on the same plain flat pure green "
             "background, even flat lighting."),
}

MOVES = {
    "walk": ("The person walks in place with a natural relaxed walking cycle, legs stepping and arms "
             "swinging in opposition, staying on the same spot. Side view, the camera is completely static "
             "and locked off, plain flat green background, even lighting."),
    "run": ("The person runs in place with a fast running cycle, knees lifting high and both feet leaving "
            "the ground, arms pumping, staying on the same spot. Side view, the camera is completely "
            "static and locked off, plain flat green background, even lighting."),
    "attack": ("The person steps forward and throws one strong straight punch with the right arm, then "
               "steps back and returns to the starting stance. The camera is completely static and locked "
               "off, plain flat green background, even lighting."),
}

WAN_NEGATIVE = (
    "camera movement, camera pan, zoom, cut, scene change, extra limbs, extra person, deformed body, "
    "morphing, blurry, text, watermark, background change, shadow, floor texture")


def z_image(prompt, seed, width=768, height=1344):
    return {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": "z_image_turbo_bf16.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "lumina2"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "6": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["5", 0]}},
        "7": {"class_type": "EmptySD3LatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "8": {"class_type": "KSampler",
              "inputs": {"model": ["4", 0], "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["7", 0],
                         "seed": seed, "steps": 8, "cfg": 1.0, "sampler_name": "res_multistep",
                         "scheduler": "simple", "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": "wi2789/performer"}},
    }


def qwen_edit(image_name, prompt, seed, width=768, height=1344):
    return {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": "qwen_image_edit_2511_int8_convrot.safetensors", "weight_dtype": "default"}},
        "3": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.1}},
        "4": {"class_type": "CFGNorm", "inputs": {"model": ["3", 0], "strength": 1.0, "pre_cfg": False}},
        "5": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image",
                         "device": "default"}},
        "6": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
        "7": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "8": {"class_type": "TextEncodeQwenImageEditPlus",
              "inputs": {"clip": ["5", 0], "prompt": prompt, "vae": ["6", 0], "image1": ["7", 0]}},
        "9": {"class_type": "TextEncodeQwenImageEditPlus",
              "inputs": {"clip": ["5", 0], "prompt": "", "vae": ["6", 0], "image1": ["7", 0]}},
        "10": {"class_type": "EmptySD3LatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "11": {"class_type": "KSampler",
               "inputs": {"model": ["4", 0], "seed": seed, "steps": 40, "cfg": 4.0, "sampler_name": "euler",
                          "scheduler": "simple", "positive": ["8", 0], "negative": ["9", 0],
                          "latent_image": ["10", 0], "denoise": 1.0}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["6", 0]}},
        "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": "wi2789/view"}},
    }


def wan_flf(image_name, prompt, seed, width=480, height=832, frames=49, fps=16, steps=20, cfg=3.5, shift=5.0, dtype="fp16"):
    """Wan2.2 I2V-A14B, two stages, full steps; first and last frame pinned to the same still.

    fp16 by default, the precision WI 2789's clips were made at. fp8_scaled without a LoRA gave NaN latents on ai2
    on 2026-11-29, cause unknown, and real frames from this graph on 2026-11-30 (WIs 2834 and 2839).
    """
    half = steps // 2
    return {
        "1": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": "wan_2.1_vae.safetensors"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": prompt}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": WAN_NEGATIVE}},
        "5": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "10": {"class_type": "UNETLoader",
               "inputs": {"unet_name": f"wan2.2_i2v_high_noise_14B_{dtype}.safetensors", "weight_dtype": "default"}},
        "20": {"class_type": "UNETLoader",
               "inputs": {"unet_name": f"wan2.2_i2v_low_noise_14B_{dtype}.safetensors", "weight_dtype": "default"}},
        "12": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["10", 0], "shift": shift}},
        "22": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["20", 0], "shift": shift}},
        "30": {"class_type": "WanFirstLastFrameToVideo",
               "inputs": {"positive": ["3", 0], "negative": ["4", 0], "vae": ["2", 0], "width": width,
                          "height": height, "length": frames, "batch_size": 1,
                          "start_image": ["5", 0], "end_image": ["5", 0]}},
        "40": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["12", 0], "add_noise": "enable", "noise_seed": seed, "steps": steps,
                          "cfg": cfg, "sampler_name": "euler", "scheduler": "simple", "positive": ["30", 0],
                          "negative": ["30", 1], "latent_image": ["30", 2], "start_at_step": 0,
                          "end_at_step": half, "return_with_leftover_noise": "enable"}},
        "41": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["22", 0], "add_noise": "disable", "noise_seed": seed, "steps": steps,
                          "cfg": cfg, "sampler_name": "euler", "scheduler": "simple", "positive": ["30", 0],
                          "negative": ["30", 1], "latent_image": ["40", 0], "start_at_step": half,
                          "end_at_step": steps, "return_with_leftover_noise": "disable"}},
        "50": {"class_type": "VAEDecode", "inputs": {"samples": ["41", 0], "vae": ["2", 0]}},
        "52": {"class_type": "SaveImage", "inputs": {"images": ["50", 0], "filename_prefix": "wi2789/clip"}},
    }


def upload(server, path):
    boundary = uuid.uuid4().hex
    data = path.read_bytes()
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{path.name}\"\r\n"
            "Content-Type: image/png\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(server + "/upload/image", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    return json.load(urllib.request.urlopen(req, timeout=120))["name"]


def run(server, graph, out, tag):
    """Queue a graph, wait for its own history entry, fetch every saved image into OUT, record the run."""
    out.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(server + "/prompt", data=json.dumps({"prompt": graph}).encode(),
                                 headers={"Content-Type": "application/json"})
    pid = json.load(urllib.request.urlopen(req, timeout=120))["prompt_id"]
    t0 = time.time()
    while True:
        hist = json.load(urllib.request.urlopen(f"{server}/history/{pid}", timeout=60))
        if pid in hist and hist[pid].get("status", {}).get("completed") is not None:
            break
        time.sleep(10)
    entry = hist[pid]
    status = entry["status"]
    files = []
    for node_out in entry.get("outputs", {}).values():
        for im in node_out.get("images", []):
            q = f"filename={im['filename']}&subfolder={im['subfolder']}&type={im['type']}"
            dest = out / f"{tag}_{im['filename']}"
            dest.write_bytes(urllib.request.urlopen(f"{server}/view?{q}", timeout=120).read())
            files.append(dest.name)
    files.sort()
    rec = {"tag": tag, "prompt_id": pid, "seconds": round(time.time() - t0, 1), "status": status,
           "files": len(files), "graph": graph}
    (out / f"{tag}.run.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps({k: rec[k] for k in ("tag", "seconds", "files")}), status.get("status_str"))
    if not status.get("completed") or not files:
        raise SystemExit(f"run {tag} did not complete: {status}")
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["performer", "view", "clip"])
    ap.add_argument("--server", default="http://127.0.0.1:7124")
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--image", type=Path)
    ap.add_argument("--which", choices=sorted(VIEWS))
    ap.add_argument("--move", choices=sorted(MOVES))
    ap.add_argument("--frames", type=int, default=49)
    ap.add_argument("--dtype", choices=["fp16", "fp8_scaled"], default="fp16")
    ap.add_argument("--width", type=int, default=480)
    ap.add_argument("--height", type=int, default=832)
    a = ap.parse_args()
    if a.stage == "performer":
        run(a.server, z_image(PERFORMER, a.seed), a.out, f"performer_s{a.seed}")
    elif a.stage == "view":
        name = upload(a.server, a.image)
        run(a.server, qwen_edit(name, VIEWS[a.which], a.seed), a.out, f"view_{a.which}_s{a.seed}")
    else:
        name = upload(a.server, a.image)
        run(a.server, wan_flf(name, MOVES[a.move], a.seed, width=a.width, height=a.height, frames=a.frames, dtype=a.dtype), a.out, f"clip_{a.move}_s{a.seed}")


if __name__ == "__main__":
    main()
