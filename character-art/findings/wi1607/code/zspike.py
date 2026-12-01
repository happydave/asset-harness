#!/usr/bin/env python3
"""WI 1607 spike: Z-Image Base step count, Base->Turbo latent handoff, weighting syntax, Fun ControlNet on Base.

Runs every job of the plan in order against a loopback ComfyUI, one prompt per job, and writes for each
`runs/<name>.run.json` (graph, prompt_id, ComfyUI's execution timestamps and cached nodes) and `out/<name>.png`.
A job whose record exists is skipped, so a rerun resumes. Stdlib only; runs under /opt/comfyui-env/bin/python.

  python zspike.py --dir ~/wi1607 --server http://127.0.0.1:7124 [--only PREFIX]
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
import urllib.request
import uuid
from pathlib import Path

BASE = "z_image_bf16.safetensors"
TURBO = "z_image_turbo_bf16.safetensors"
CLIP = "qwen_3_4b.safetensors"
VAE = "ae.safetensors"
CN = "Z-Image-Turbo-Fun-Controlnet-Union-2.1-2602-8steps.safetensors"

CHARACTER = (
    "Three-quarter bust portrait of an adult tiefling warlock. Her skin is a deep crimson\n"
    "pigment; two thick, spiralling ram horns emerge from her temples and curve back over\n"
    "her hair; her eyes are solid gold with no pupils and no visible whites. Waist-length\n"
    "black hair, braided at one side. She wears blackened scale mail over a high-collared\n"
    "oxblood coat, with a single tarnished brass clasp at the throat. Her expression is\n"
    "guarded and level. Behind her, an out-of-focus stone hall lit by a low fire.\n"
    "Soft warm key light from the lower left, cool ambient fill from the right.\n"
    "Painterly Western fantasy illustration, visible brushwork, muted earth palette with\n"
    "crimson and gold accents. The image is a painting, not a photograph.")
INTERIOR = (
    "Wide interior view, at a low eye level, of a crowded roadside tavern at night. A hewn stone "
    "fireplace burns on the left wall; soot-blackened oak beams cross a low plaster ceiling hung with "
    "dried herbs and an iron ring chandelier of candles. A long oak bar runs along the right side, "
    "backed by shelves of green and brown bottles and three wooden kegs. Patrons in travelling cloaks "
    "sit at rough trestle tables with pewter tankards; a dog sleeps by the hearth. Warm firelight "
    "and candlelight against deep blue shadow in the corners. Painterly Western fantasy illustration, "
    "visible brushwork, muted earth palette with amber accents. The image is a painting, not a "
    "photograph.")
NEGATIVE = ("blurry, jpeg artifacts, watermark, text, caption, title, deformed, extra limbs, "
            "bad anatomy, photograph, photorealistic, 3d render, cgi, plastic skin")
FIXTURES = {"char": (CHARACTER, 832, 1216), "int": (INTERIOR, 1280, 720)}


def common(prompt: str, unet: str, width: int, height: int) -> dict:
    return {
        "1": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": CLIP, "type": "lumina2", "device": "default"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 0]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE, "clip": ["1", 0]}},
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "5": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["4", 0], "shift": 3.0}},
        "6": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "13": {"class_type": "EmptySD3LatentImage",
               "inputs": {"width": width, "height": height, "batch_size": 1}},
    }


def ksampler(model, latent, seed, steps, cfg, denoise=1.0):
    return {"class_type": "KSampler",
            "inputs": {"model": model, "seed": seed, "steps": steps, "cfg": cfg,
                       "sampler_name": "euler", "scheduler": "simple",
                       "positive": ["2", 0], "negative": ["3", 0],
                       "latent_image": latent, "denoise": denoise}}


def finish(g: dict, samples, name: str) -> dict:
    g["15"] = {"class_type": "VAEDecode", "inputs": {"samples": samples, "vae": ["6", 0]}}
    g["20"] = {"class_type": "SaveImage", "inputs": {"images": ["15", 0], "filename_prefix": f"wi1607/{name}"}}
    return g


def g_single(fixture, seed, unet, steps, cfg, name, prompt=None):
    text, w, h = FIXTURES[fixture]
    g = common(prompt or text, unet, w, h)
    g["14"] = ksampler(["5", 0], ["13", 0], seed, steps, cfg)
    return finish(g, ["14", 0], name)


def g_handoff(fixture, seed, denoise, name):
    text, w, h = FIXTURES[fixture]
    g = common(text, BASE, w, h)
    g["14"] = ksampler(["5", 0], ["13", 0], seed, 28, 4.0)
    g["24"] = {"class_type": "UNETLoader", "inputs": {"unet_name": TURBO, "weight_dtype": "default"}}
    g["25"] = {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["24", 0], "shift": 3.0}}
    g["16"] = ksampler(["25", 0], ["14", 0], seed, 8, 1.0, denoise)
    return finish(g, ["16", 0], name)


def g_control(seed, unet, steps, cfg, strength, control_image, name):
    text, w, h = FIXTURES["int"]
    g = common(text, unet, w, h)
    g["30"] = {"class_type": "LoadImage", "inputs": {"image": control_image}}
    g["31"] = {"class_type": "Canny", "inputs": {"image": ["30", 0], "low_threshold": 0.4,
                                                 "high_threshold": 0.8}}
    g["32"] = {"class_type": "ModelPatchLoader", "inputs": {"name": CN}}
    g["33"] = {"class_type": "ZImageFunControlnet",
               "inputs": {"model": ["5", 0], "model_patch": ["32", 0], "vae": ["6", 0],
                          "strength": strength, "image": ["31", 0]}}
    g["14"] = ksampler(["33", 0], ["13", 0], seed, steps, cfg)
    g["21"] = {"class_type": "SaveImage", "inputs": {"images": ["31", 0],
                                                     "filename_prefix": f"wi1607/{name}_control"}}
    return finish(g, ["14", 0], name)


def g_canny(image, name):
    return {"30": {"class_type": "LoadImage", "inputs": {"image": image}},
            "31": {"class_type": "Canny", "inputs": {"image": ["30", 0], "low_threshold": 0.4,
                                                     "high_threshold": 0.8}},
            "20": {"class_type": "SaveImage", "inputs": {"images": ["31", 0],
                                                         "filename_prefix": f"wi1607/{name}"}}}


def plan():
    """(name, graph-builder, inputs-to-stage) in run order: Base block, Turbo block, handoffs, ControlNet."""
    jobs = []
    for fx, seeds in (("char", (1, 2)), ("int", (1, 2))):
        for s in seeds:
            for st in (20, 28, 36):
                jobs.append((f"S{st}_{fx}_s{s}", lambda fx=fx, s=s, st=st, n=None:
                             g_single(fx, s, BASE, st, 4.0, n), []))
    for s in (3, 4):
        jobs.append((f"S28_char_s{s}", lambda s=s, n=None: g_single("char", s, BASE, 28, 4.0, n), []))
    for s in (1, 2):
        for wt in ("1.6", "0.3"):
            p = CHARACTER.replace("a deep crimson\npigment", f"a (deep crimson:{wt})\npigment")
            assert p != CHARACTER
            jobs.append((f"W{wt.replace('.', '')}_char_s{s}", lambda s=s, p=p, n=None:
                         g_single("char", s, BASE, 28, 4.0, n, prompt=p), []))
    jobs.append(("S20_char_s1_repeat", lambda n=None: g_single("char", 1, BASE, 20, 4.0, n), []))
    for fx, seeds in (("char", (1, 2, 3, 4)), ("int", (1, 2))):
        for s in seeds:
            jobs.append((f"T9_{fx}_s{s}", lambda fx=fx, s=s, n=None: g_single(fx, s, TURBO, 9, 1.0, n), []))
    jobs.append(("T9_char_s1_repeat", lambda n=None: g_single("char", 1, TURBO, 9, 1.0, n), []))
    for fx, seeds in (("char", (1, 2, 3, 4)), ("int", (1, 2))):
        for s in seeds:
            for d in (0.35, 0.45, 0.55):
                jobs.append((f"H{int(d * 100)}_{fx}_s{s}", lambda fx=fx, s=s, d=d, n=None:
                             g_handoff(fx, s, d, n), []))
    ctrl = "T9_int_s1.png"
    jobs.append(("C_turbo_int_s2", lambda n=None: g_control(2, TURBO, 9, 1.0, 1.0, ctrl, n), [ctrl]))
    jobs.append(("C_base10_int_s2", lambda n=None: g_control(2, BASE, 28, 4.0, 1.0, ctrl, n), [ctrl]))
    jobs.append(("C_base07_int_s2", lambda n=None: g_control(2, BASE, 28, 4.0, 0.7, ctrl, n), [ctrl]))
    for src in ("C_turbo_int_s2", "C_base10_int_s2", "C_base07_int_s2", "S28_int_s2", "T9_int_s2"):
        jobs.append((f"E_{src}", lambda src=src, n=None: g_canny(f"{src}.png", n), [f"{src}.png"]))
    return jobs


def post(server, path, body):
    req = urllib.request.Request(server + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def get(server, path):
    with urllib.request.urlopen(server + path, timeout=30) as r:
        return json.loads(r.read())


def run(server: str, d: Path, name: str, graph: dict) -> None:
    pid = post(server, "/prompt", {"prompt": graph, "client_id": uuid.uuid4().hex})["prompt_id"]
    t0 = time.time()
    while True:
        h = get(server, f"/history/{pid}")
        if pid in h and h[pid].get("status", {}).get("completed") is not None:
            entry = h[pid]
            if entry["status"].get("status_str") != "error" and entry["status"].get("completed"):
                break
            if entry["status"].get("status_str") == "error":
                raise SystemExit(f"{name}: ComfyUI error: {json.dumps(entry['status'])[:2000]}")
        time.sleep(1)
    msgs = {m[0]: m[1] for m in entry["status"]["messages"]}
    start = msgs.get("execution_start", {}).get("timestamp")
    end = msgs.get("execution_success", {}).get("timestamp")
    images = [im for node in entry["outputs"].values() for im in node.get("images", [])]
    main = [im for im in images if not im["filename"].startswith(f"{name}_control")]
    src = d / "output" / main[0]["subfolder"] / main[0]["filename"]
    shutil.copyfile(src, d / "out" / f"{name}.png")
    for im in images:
        if im["filename"].startswith(f"{name}_control"):
            shutil.copyfile(d / "output" / im["subfolder"] / im["filename"], d / "out" / f"{name}_control.png")
    rec = {"name": name, "prompt_id": pid, "graph": graph,
           "exec_seconds": (end - start) / 1000 if start and end else None,
           "client_seconds": round(time.time() - t0, 2),
           "cached_nodes": msgs.get("execution_cached", {}).get("nodes"),
           "outputs": images, "finished": time.strftime("%FT%T%z")}
    (d / "runs" / f"{name}.run.json").write_text(json.dumps(rec, indent=2))
    print(f"{time.strftime('%FT%T')} {name} exec={rec['exec_seconds']} cached={rec['cached_nodes']}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--server", default="http://127.0.0.1:7124")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    d = Path(a.dir).expanduser()
    for sub in ("runs", "out"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    for name, build, stage in plan():
        if not name.startswith(a.only) or (d / "runs" / f"{name}.run.json").exists():
            continue
        for f in stage:
            shutil.copyfile(d / "out" / f, d / "input" / f)
        run(a.server.rstrip("/"), d, name, build(n=name))
    print(f"{time.strftime('%FT%T')} plan done", flush=True)


if __name__ == "__main__":
    main()
