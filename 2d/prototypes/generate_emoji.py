#!/usr/bin/env python3
"""Generate small symbolic RGBA icons (Slack-emoji targets) with Z-Image, cut out by key colour.

The graph is txt2img on a key-colour ground: no ControlNet. An emoji has no posed structure to
control — the subject is a single centred symbol — so the ControlNet path in
`run_zimage_controlnet.py` has nothing to steer, and Z-Image `base` cannot use it anyway (WI 924).

  CLIPTextEncode -> KSampler (Z-Image base) -> VAEDecode
                 -> opaque PNG on the key -> cliptools `still` -> RGBA PNG

`base`, not `turbo`: this driver's job is VARIETY across seeds, and per `skills/prompting-z-image`
Turbo ignores negatives and shows almost no seed-to-seed variation.

Emits one RGBA PNG per candidate plus a per-candidate recipe JSON carrying the full prompt, seed,
sampler settings, model artifacts and the exact submitted graph — everything needed to replay it.
The opaque render is kept alongside so a bad cut-out is diagnosable rather than merely observed.

Clean-licence stack only (Apache-2.0): Z-Image. No background-removal model, no LoRAs, no finetunes.

Stdlib + requests; the cut-out runs in the cliptools venv.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import requests

import comfy_client
import key_ground

# --- installed artifact names on the target server (shared with the other 2d/pbr generators) ---
CLIP = "qwen_3_4b.safetensors"
CLIP_TYPE = "lumina2"
VAE = "ae.safetensors"

MODELS = {
    "base": {"unet": "z_image_bf16.safetensors", "steps": 20, "cfg": 4.0,
             "sampler": "euler", "scheduler": "simple", "shift": 3.0, "zero_negative": False},
    "zanime": {"unet": "z-anime-base-bf16.safetensors", "steps": 20, "cfg": 4.0,
               "sampler": "euler", "scheduler": "simple", "shift": 3.0, "zero_negative": False},
    # Speed fallback only. Turbo ignores the negative and barely varies with seed, which costs this
    # driver the one thing it is for.
    "turbo": {"unet": "z_image_turbo_bf16.safetensors", "steps": 8, "cfg": 1.0,
              "sampler": "res_multistep", "scheduler": "simple", "shift": 3.0, "zero_negative": True},
}

# The emoji style anchor. Its ground clause is load-bearing for the CUT-OUT, not for the look: the subject must be
# SMALL IN AN EMPTY FRAME. Asking for a "flat vector icon" alone yields full-bleed artwork with no ground at all, and
# the keyer then refuses it.
#
# The remaining clauses serve small-size legibility: one subject, a bold closed silhouette, thick
# outline, few internal details.
STYLE = (
    "a small flat vector icon, centered on a large {ground}, "
    "generous empty space around it, thick dark outline, "
    "bold saturated colors, strong high contrast, minimal internal detail, one single subject"
)

# Negatives guard the failure modes that specifically ruin an emoji: incidental lettering (which
# degrades to noise at display size), fine detail (which disappears entirely), and a pale fill
# that does not read on a light page.
NEGATIVE = (
    "text, letters, words, caption, title, watermark, signature, logo, "
    "thin delicate lines, fine intricate detail, busy cluttered composition, "
    "photorealistic, blurry, low contrast, pale washed out colors, white fill, "
    "drop shadow, full-bleed background, multiple separate objects"
)

# Concept directions: distinct READINGS of "we live in a world of magic" — the sentiment of something
# working impossibly well, the future having arrived. Not restyles of one idea.
#
# Prompt hygiene (repo hard gate, music-video/license-lane.md): no franchise, character, or
# named-work references. The stock cultural images of "magic" are mostly franchise wizards, so these
# directions deliberately reach for generic objects (hat, wand, hand, screen, circuit) instead.
# Each subject names its own strong colours, and one that wears the default key is in DIRECTION_KEYS.
DIRECTIONS = {
    "hat-on-laptop": (
        "a deep blue pointed wizard hat covered in gold stars, resting on top of a dark grey "
        "open laptop computer, a few gold sparkles rising from the screen"
    ),
    "hand-sparkles": (
        "a bright blue glowing screen with a dark silhouetted hand in front of it, fingers spread, "
        "trailing a curve of gold sparkles"
    ),
    "hat-and-wand": (
        "a glossy black top hat tipped on its side with a black wand and a burst of gold stars "
        "spilling out of it"
    ),
    "glowing-object": (
        "a red coffee mug ringed by a bright gold halo of light, orange beams and small gold stars "
        "radiating outward from it"
    ),
    "circuit-bloom": (
        "a dark green circuit board chip with gold traces, blooming into a spray of bright cyan "
        "stars and sparkles"
    ),
}
DIRECTION_KEYS = {"circuit-bloom": "magenta", "glowing-object": "magenta"}  # a gold glow fades to lime over green

DEFAULT_SEEDS = (11, 22, 33)


def compose(subject: str, style: str = STYLE, key: str = key_ground.DEFAULT_KEY) -> str:
    return f"{key_ground.fill(style, key)}, {subject}"


def build_graph(prompt: str, negative: str, seed: int, size: int, prefix: str,
                model: str = "base", steps: int | None = None, cfg: float | None = None) -> dict:
    """Z-Image txt2img. Saves the opaque render (node 15), which `run_one` cuts out."""
    if model not in MODELS:
        raise SystemExit(f"unknown model {model!r}; valid: {', '.join(MODELS)}")
    preset = MODELS[model]
    steps = preset["steps"] if steps is None else steps
    cfg = preset["cfg"] if cfg is None else cfg
    negative_node = (
        {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["2", 0]}}
        if preset["zero_negative"]
        else {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["1", 0]}}
    )
    return {
        "1": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": CLIP, "type": CLIP_TYPE, "device": "default"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 0]}},
        "3": negative_node,
        "4": {"class_type": "UNETLoader",
              "inputs": {"unet_name": preset["unet"], "weight_dtype": "default"}},
        "5": {"class_type": "ModelSamplingAuraFlow",
              "inputs": {"model": ["4", 0], "shift": preset["shift"]}},
        "6": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "7": {"class_type": "EmptySD3LatentImage",
              "inputs": {"width": size, "height": size, "batch_size": 1}},
        "8": {"class_type": "KSampler",
              "inputs": {"model": ["5", 0], "seed": seed, "steps": steps, "cfg": cfg,
                         "sampler_name": preset["sampler"], "scheduler": preset["scheduler"],
                         "positive": ["2", 0], "negative": ["3", 0],
                         "latent_image": ["7", 0], "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["6", 0]}},
        "15": {"class_type": "SaveImage",
               "inputs": {"images": ["9", 0], "filename_prefix": f"{prefix}_opaque"}},
    }


def recipe(prompt: str, negative: str, seed: int, size: int, model: str, graph: dict, key: str) -> dict:
    """Everything needed to replay this candidate exactly."""
    preset = MODELS[model]
    ks = graph["8"]["inputs"]
    return {
        "prompt": prompt,
        "negative": None if preset["zero_negative"] else negative,
        "seed": seed,
        "size": size,
        "model": model,
        "key": key,
        "sampling": {"steps": ks["steps"], "cfg": ks["cfg"], "sampler": ks["sampler_name"],
                     "scheduler": ks["scheduler"], "shift": preset["shift"]},
        "models": {"unet": preset["unet"], "clip": CLIP, "vae": VAE},
        "graph": graph,
    }


def _download_node(server: str, hist: dict, node_id: str, dest: Path) -> Path:
    """Download one specific node's image to `dest`.

    Deliberately NOT comfy_client.download_outputs: that walks the history entry's nodes in server
    order, with no guarantee which image is which. The node id is the identity, so address it directly."""
    entry = hist.get("outputs", {}).get(node_id, {})
    images = entry.get("images", [])
    if not images:
        raise SystemExit(f"node {node_id} produced no image; outputs={list(hist.get('outputs', {}))}")
    item = images[0]
    r = requests.get(f"{server.rstrip('/')}/view",
                     params={"filename": item["filename"], "subfolder": item.get("subfolder", ""),
                             "type": item.get("type", "output")}, timeout=120)
    r.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    return dest


def run_one(server: str, graph: dict, out_dir: Path, stem: str, backstop: float | None, key: str) -> Path | None:
    """Queue one graph, wait for terminal state, save `<stem>_opaque.png` and cut it out to `<stem>.png`.
    None when the keyer refuses the picture; the opaque render is kept."""
    pid = comfy_client.queue(server, graph)
    hist = comfy_client.wait_for_history(server, pid, backstop=backstop, label=stem)
    opaque = _download_node(server, hist, "15", out_dir / f"{stem}_opaque.png")
    rgba = out_dir / f"{stem}.png"
    return rgba if key_ground.cut(opaque, rgba, key) else None


def generate(server: str, out_dir: Path, directions: dict[str, str], seeds, size: int,
             model: str, style: str, negative: str, backstop: float | None,
             steps: int | None = None, cfg: float | None = None, key: str | None = None) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    for name, subject in directions.items():
        ground = key or DIRECTION_KEYS.get(name, key_ground.DEFAULT_KEY)
        prompt = compose(subject, style, ground)
        for seed in seeds:
            stem = f"{name}_s{seed}"
            graph = build_graph(prompt, negative, seed, size, f"asset_harness/emoji_{stem}",
                                model=model, steps=steps, cfg=cfg)
            print(f"[{stem}] queueing ...", flush=True)
            rgba = run_one(server, graph, out_dir, stem, backstop, ground)
            (out_dir / f"{stem}.recipe.json").write_text(
                json.dumps(recipe(prompt, negative, seed, size, model, graph, ground), indent=2),
                encoding="utf-8")
            print(f"[{stem}] -> {rgba.name if rgba else 'not cut out'}", flush=True)
            if rgba:
                made.append(rgba)
    return made


def replay(server: str, recipe_path: Path, out_dir: Path, stem: str,
           backstop: float | None) -> Path | None:
    """Re-run a recorded recipe from its own record. The reproducibility check (plan Scenario 3b)."""
    rec = json.loads(recipe_path.read_text(encoding="utf-8"))
    node = key_ground.removal_node(rec["graph"])
    if node:
        raise SystemExit(f"{recipe_path}: this recipe's graph loads a background-removal model, at node {node}; its "
                         f"licence is not clean, so generate the subject again on a key colour instead")
    return run_one(server, rec["graph"], out_dir, stem, backstop, rec["key"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--server", default=comfy_client.DEFAULT_SERVER)
    ap.add_argument("--out", default="outputs/emoji", help="output directory")
    ap.add_argument("--model", default="base", choices=sorted(MODELS))
    ap.add_argument("--size", type=int, default=1024, help="square generation resolution")
    ap.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_SEEDS))
    ap.add_argument("--directions", nargs="+", default=None,
                    help=f"subset of: {', '.join(DIRECTIONS)} (default: all)")
    ap.add_argument("--subject", default=None,
                    help="one-off subject, generated under the name given by --name")
    ap.add_argument("--name", default="custom", help="direction name for --subject")
    ap.add_argument("--style", default=STYLE)
    ap.add_argument("--negative", default=NEGATIVE)
    ap.add_argument("--steps", type=int, default=None, help="override the preset step count")
    ap.add_argument("--cfg", type=float, default=None, help="override the preset cfg")
    ap.add_argument("--backstop", type=float, default=None,
                    help="seconds before giving up on a job (default: no cap — a running job is "
                         "not a timeout; see comfy_client)")
    ap.add_argument("--key", default=None, choices=key_ground.KEYS,
                    help=f"ground colour for every subject (default: {key_ground.DEFAULT_KEY}, or the direction's own)")
    ap.add_argument("--replay", default=None, metavar="RECIPE.json",
                    help="re-run a recorded recipe instead of generating")
    args = ap.parse_args()

    key_ground.require_keyer()
    out_dir = Path(args.out)
    if args.replay:
        stem = Path(args.replay).stem.replace(".recipe", "") + "_replay"
        made = replay(args.server, Path(args.replay), out_dir, stem, args.backstop)
        if made is None:
            raise SystemExit(1)
        print("  ", made)
        return

    if args.subject:
        directions = {args.name: args.subject}
    elif args.directions:
        unknown = [d for d in args.directions if d not in DIRECTIONS]
        if unknown:
            raise SystemExit(f"unknown direction(s): {', '.join(unknown)}; "
                             f"valid: {', '.join(DIRECTIONS)}")
        directions = {d: DIRECTIONS[d] for d in args.directions}
    else:
        directions = DIRECTIONS

    made = generate(args.server, out_dir, directions, args.seeds, args.size,
                    args.model, args.style, args.negative, args.backstop,
                    steps=args.steps, cfg=args.cfg, key=args.key)
    asked = len(directions) * len(args.seeds)
    print(f"\n{len(made)} of {asked} cut out in {out_dir}")
    if len(made) < asked:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
