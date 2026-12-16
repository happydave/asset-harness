"""WI 2871: is a black Fun-Control clip's NaN in the latent, the VAE decode or the VAE encode?

    nan_split.py run --cell head --seed 1 --out DIR [--server URL] [--limit 900] [--vram FILE]
    nan_split.py encode --out DIR               the control videos through a regular and a tiled encode, no UNet
    nan_split.py decode --latent NAME --out DIR a saved latent (in the server's input folder) decoded both ways
    nan_split.py check PATH...                  NaN and range of .latent files, luma sd of .png folders

`run` is drive.py's graph with the final latent saved before any decode, then decoded twice: the regular VAEDecode
WI 2850 used (which falls back to tiles by itself when it runs out of memory) and an explicit VAEDecodeTiled.
Each call queues one prompt and exits 3 when the prompt outlives --limit; it never interrupts or kills anything.
"""
import argparse
import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

import drive

PRE = "wi2871"


def tiled_decode(samples):
    # 256 px tiles with a quarter overlap, what ComfyUI's own out-of-memory fallback starts from.
    return {"class_type": "VAEDecodeTiled", "inputs": {"samples": samples, "vae": ["2", 0], "tile_size": 256,
            "overlap": 64, "temporal_size": 4096, "temporal_overlap": 4}}


def save_latent(samples, name):
    return {"class_type": "SaveLatent", "inputs": {"samples": samples, "filename_prefix": f"{PRE}/{name}"}}


def save_images(images, name):
    return {"class_type": "SaveImage", "inputs": {"images": images, "filename_prefix": f"{PRE}/{name}"}}


def run_graph(cell, seed, tag):
    g = drive.graph(cell, seed, tag)
    g["5"]["inputs"]["image"] = f"{PRE}/guard_s4.png"
    g["6"]["inputs"]["file"] = f"{PRE}/{cell}.mp4"
    g["52"] = save_images(["50", 0], f"{tag}_regular")
    g["60"] = save_latent(["40", 0], f"{tag}_high")
    g["62"] = save_latent(["41", 0], f"{tag}_final")
    g["70"] = tiled_decode(["41", 0])
    g["72"] = save_images(["70", 0], f"{tag}_tiled")
    return g


def encode_graph():
    g = {"2": {"class_type": "VAELoader", "inputs": {"vae_name": drive.VAE}}}
    for i, cell in enumerate(("chest", "head", "knock")):
        n = 100 * (i + 1)
        g[str(n)] = {"class_type": "LoadVideo", "inputs": {"file": f"{PRE}/{cell}.mp4"}}
        g[str(n + 1)] = {"class_type": "GetVideoComponents", "inputs": {"video": [str(n), 0]}}
        g[str(n + 2)] = {"class_type": "VAEEncode", "inputs": {"pixels": [str(n + 1), 0], "vae": ["2", 0]}}
        g[str(n + 3)] = {"class_type": "VAEEncodeTiled", "inputs": {"pixels": [str(n + 1), 0], "vae": ["2", 0],
                         "tile_size": 256, "overlap": 64, "temporal_size": 4096, "temporal_overlap": 4}}
        g[str(n + 4)] = save_latent([str(n + 2), 0], f"enc_{cell}_regular")
        g[str(n + 5)] = save_latent([str(n + 3), 0], f"enc_{cell}_tiled")
    return g


def decode_graph(latent, tag):
    return {
        "1": {"class_type": "LoadLatent", "inputs": {"latent": latent}},
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": drive.VAE}},
        "50": {"class_type": "VAEDecode", "inputs": {"samples": ["1", 0], "vae": ["2", 0]}},
        "52": save_images(["50", 0], f"{tag}_regular"),
        "70": tiled_decode(["1", 0]),
        "72": save_images(["70", 0], f"{tag}_tiled"),
    }


def submit(server, graph, out, tag, limit, vram):
    bad = drive.refused(graph)
    if bad:
        raise SystemExit(f"graph holds banned nodes: {bad}")
    out.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    if vram:
        def sample():
            with open(out / f"{tag}.vram", "w") as f:
                while not stop.wait(1):
                    f.write(f"{time.time():.0f} {Path(vram).read_text().strip()}\n")
                    f.flush()
        threading.Thread(target=sample, daemon=True).start()
    req = urllib.request.Request(server + "/prompt", data=json.dumps({"prompt": graph}).encode(),
                                 headers={"Content-Type": "application/json"})
    pid = json.load(urllib.request.urlopen(req, timeout=60))["prompt_id"]
    t0 = time.monotonic()
    entry = None
    while time.monotonic() - t0 < limit:
        time.sleep(2)
        try:
            entry = json.load(urllib.request.urlopen(f"{server}/history/{pid}", timeout=30)).get(pid)
        except OSError:
            continue
        if entry and entry.get("status", {}).get("completed") is not None:
            break
        entry = None
    stop.set()
    rec = {"tag": tag, "prompt_id": pid, "seconds": round(time.monotonic() - t0, 1), "graph": graph,
           "status": entry["status"] if entry else "over the time limit", "outputs": entry["outputs"] if entry else None}
    (out / f"{tag}.run.json").write_text(json.dumps(rec, indent=1))
    ok = bool(entry) and entry["status"].get("status_str") == "success"
    print(json.dumps({"tag": tag, "seconds": rec["seconds"], "ok": ok, "finished": bool(entry)}), flush=True)
    sys.exit(0 if ok else 1 if entry else 3)


def check(path):
    path = Path(path)
    if path.suffix == ".latent":
        import torch
        from safetensors.torch import load_file
        t = load_file(str(path))["latent_tensor"].float()
        fin = torch.isfinite(t)
        r = {"shape": list(t.shape), "values": t.numel(), "nonfinite": int((~fin).sum())}
        if fin.any():
            r.update(min=round(t[fin].min().item(), 3), max=round(t[fin].max().item(), 3), sd=round(t[fin].std().item(), 4))
        return {"file": path.name, **r}
    from PIL import Image, ImageStat
    groups = {}
    for p in sorted(path.glob("*.png")):
        groups.setdefault(p.name.rsplit("_", 2)[0], []).append(ImageStat.Stat(Image.open(p).convert("L")).stddev[0])
    return {"dir": str(path), "clips": {k: {"frames": len(v), "sd_min": round(min(v), 2), "sd_max": round(max(v), 2)}
                                        for k, v in groups.items()}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["run", "encode", "decode", "check"])
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--cell", choices=sorted(drive.CELLS))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--take", default="", help="a suffix that tells repeats apart")
    ap.add_argument("--latent")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--server", default="http://127.0.0.1:7124")
    ap.add_argument("--limit", type=int, default=900)
    ap.add_argument("--vram", help="a file holding the card's used bytes, sampled every second")
    a = ap.parse_args()
    if a.action == "check":
        for p in a.paths:
            print(json.dumps(check(p)))
        return
    if a.action == "run":
        tag = f"{a.cell}_s{a.seed}{a.take}"
        g = run_graph(a.cell, a.seed, tag)
    elif a.action == "encode":
        tag, g = "encode" + a.take, encode_graph()
    else:
        tag = "redecode_" + a.latent.split(".")[0] + a.take
        g = decode_graph(a.latent, tag)
    submit(a.server, g, a.out, tag, a.limit, a.vram)


if __name__ == "__main__":
    main()
