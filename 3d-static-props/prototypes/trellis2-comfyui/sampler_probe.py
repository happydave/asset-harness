#!/usr/bin/env python3
"""Whether TRELLIS.2's sampling is sound on a GPU (WI 3278, H4). Runs inside the ComfyUI container, with no server.

    sampler_probe.py capture GRAPH.json OUT [--FLAG ...]     run an API graph up to the shape decode, in this process;
                                                             save the shape latent, the raw mesh, and the first and
                                                             last model call of each sampler with every block's output
    sampler_probe.py mesh GRAPH.json OUT NUDGE [--FLAG ...]  the same without the model calls; NUDGE changes each
                                                             sampler's starting noise by a thousandth, differently for
                                                             each number; 0 changes nothing
    sampler_probe.py latent GRAPH.json OUT [--FLAG ...]      the shape latent alone, with no decode
    sampler_probe.py reference OUT TYPE [--FLAG ...] --cpu   repeat those calls on the CPU in TYPE, float32 or bfloat16
    sampler_probe.py compare OUT                             each block's error: the GPU's and the CPU's bfloat16,
                                                             both against the CPU's float32

The CPU's bfloat16 error gives the scale of rounding, not a pass mark: the CPU and the GPU round their int8 layers
differently. Blocks run one after the other, so an error carries into the blocks after it. Each block keeps the same
sample of rows: the last 256, those around 65,536, and 2,000 others. The model call alone is compared, not the steps
between calls, the upsample or the image encoder.
"""
import hashlib
import json
import os
import re
import sys
import time

sys.path.insert(0, "/opt/comfyui")
COMMAND, ARGS = sys.argv[1], [a for a in sys.argv[2:] if not a.startswith("--")]
sys.argv = [sys.argv[0]] + [a for a in sys.argv[2:] if a.startswith("--")]

import torch  # noqa: E402

UNET = "trellis_2_int8_convrot.safetensors"


def say(*parts, sep=" "):
    print(*parts, sep=sep, flush=True)


def to_cpu(value):
    """Tensors on the CPU, plain values kept, anything else (functions, patches) dropped."""
    if isinstance(value, torch.Tensor):
        return value.detach().to("cpu", copy=True)
    if isinstance(value, dict):
        return {k: to_cpu(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_cpu(v) for v in value]
    return value if isinstance(value, (int, float, str, bool, type(None))) else None


def rows_of(count):
    picked = [torch.arange(max(0, count - 256), count), torch.arange(65536 - 64, 65536 + 64),
              torch.randint(count, (2000,), generator=torch.Generator().manual_seed(3278))]
    rows = torch.cat(picked).unique()
    return rows[rows < count]


def flat(output):
    feats = getattr(output, "feats", output)
    return feats.reshape(-1, feats.shape[-1])


class Blocks:
    """Forward hooks that keep the sampled rows of every transformer block's output."""

    def __init__(self, model):
        self.kept = {}
        for name, module in model.named_modules():
            if re.search(r"blocks\.\d+$", name):
                module.register_forward_hook(lambda _m, _i, output, name=name: self.keep(name, output))

    def keep(self, name, output):
        feats = flat(output)
        self.kept[name] = feats[rows_of(feats.shape[0]).to(feats.device)].float().cpu()

    def take(self):
        kept, self.kept = self.kept, {}
        return kept


def start():
    import asyncio
    import comfy.options
    comfy.options.enable_args_parsing()
    import nodes
    asyncio.run(nodes.init_extra_nodes(init_custom_nodes=True, init_api_nodes=False))
    return nodes


def capture():
    nodes = start()
    from comfy.ldm.trellis2 import model as trellis
    graph, out = json.load(open(ARGS[0])), ARGS[1]
    calls, state, done = {}, {"node": None, "blocks": None, "count": 0}, {}
    forward = trellis.Trellis2.forward

    def recorded(self, x, timestep, context, **kwargs):
        state["blocks"] = state["blocks"] or Blocks(self)
        result = forward(self, x, timestep, context, **kwargs)
        options = kwargs.pop("transformer_options", {})
        call = {"x": x, "timestep": timestep, "context": context, "kwargs": kwargs,
                "cond_or_uncond": options.get("cond_or_uncond")}
        call = to_cpu(call)
        call.update(index=state["count"], dtype=str(x.dtype), out=to_cpu(result), blocks=state["blocks"].take())
        calls[state["node"], "first" if state["count"] == 0 else "last"] = call
        state["count"] += 1
        return result

    if COMMAND == "capture":
        trellis.Trellis2.forward = recorded
    nudge = int(ARGS[2]) if COMMAND == "mesh" else 0
    if nudge:
        import comfy.sample
        prepare = comfy.sample.prepare_noise

        def nudged(latent_image, seed, *args, **kwargs):
            noise = prepare(latent_image, seed, *args, **kwargs)
            generator = torch.Generator().manual_seed(1000 * nudge + int(state["node"]))
            extra = torch.randn(noise.shape, generator=generator, dtype=noise.dtype)
            say(f"nudge {nudge}: starting noise {tuple(noise.shape)} changed")
            return noise + 1e-3 * extra

        comfy.sample.prepare_noise = nudged

    def run(key):
        if key not in done:
            node = graph[key]
            inputs = {k: run(v[0])[v[1]] if isinstance(v, list) else v for k, v in node["inputs"].items()}
            cls = nodes.NODE_CLASS_MAPPINGS[node["class_type"]]
            state.update(node=key, count=0)
            started = time.time()
            if hasattr(cls, "define_schema"):
                result = cls.execute(**inputs)
            else:
                result = getattr(cls(), cls.FUNCTION)(**inputs)
            done[key] = getattr(result, "args", result)
            say(f"node {key} {node['class_type']}: {time.time() - started:.1f} s, {state['count']} model calls")
        return done[key]

    (decode,) = [k for k, n in graph.items() if n["class_type"] == "VaeDecodeShapeTrellis"]
    with torch.inference_mode():
        latent = run(graph[decode]["inputs"]["samples"][0])[0]
        torch.save(to_cpu(latent), f"{out}_latent.pt")
        for key in (k for k, n in graph.items() if k in done and n["class_type"] == "KSampler"):
            coords = to_cpu(done[key][0]).get("coords")
            if isinstance(coords, torch.Tensor):
                places = hashlib.sha256(coords.numpy().tobytes()).hexdigest()[:12]
                say(f"node {key}: {len(coords)} tokens, places {places}")
        if COMMAND == "latent":
            say(f"latent {tuple(latent['samples'].shape)}")
            return
        if calls:
            torch.save(calls, f"{out}_calls.pt")
        for (node, which), call in calls.items():
            say(f"call {node} {which}: index {call['index']}, input {tuple(call['x'].shape)} {call['dtype']}")
        mesh = run(decode)[0]
    v, f = mesh.vertices.reshape(-1, 3).float().cpu(), mesh.faces.reshape(-1, 3).cpu()
    torch.save({"v": v, "f": f}, f"{out}_raw.pt")
    say(f"raw mesh: vertices {v.shape[0]} faces {f.shape[0]}, non-finite {int((~torch.isfinite(v)).any(1).sum())}")


def reference():
    nodes = start()
    import comfy.model_management
    out, dtype = ARGS[0], {"float32": torch.float32, "bfloat16": torch.bfloat16}[ARGS[1]]
    assert comfy.model_management.get_torch_device().type == "cpu", "needs --cpu"
    calls = torch.load(f"{out}_calls.pt", map_location="cpu", weights_only=False)
    patcher = nodes.UNETLoader().load_unet(UNET, "default")[0]
    comfy.model_management.load_models_gpu([patcher])
    model = patcher.model.diffusion_model
    blocks, results = Blocks(model), {}

    def cast(value):
        floating = isinstance(value, torch.Tensor) and value.is_floating_point()
        return value.to(dtype) if floating and value.dtype != torch.float64 else value

    with torch.inference_mode():
        for key, call in calls.items():
            started = time.time()
            # The model rounds the timestep to its own type, so every arm gets the one the GPU used.
            timestep = call["timestep"].to(getattr(torch, call["dtype"].removeprefix("torch.")))
            result = model(cast(call["x"]), cast(timestep), cast(call["context"]),
                           transformer_options={"cond_or_uncond": call["cond_or_uncond"]},
                           **{k: cast(v) for k, v in call["kwargs"].items()})
            results[key] = {"out": result.float(), "blocks": blocks.take()}
            say(f"call {' '.join(key)}: {time.time() - started:.1f} s")
            torch.save(results, f"{out}_{ARGS[1]}.pt")


def error(got, want):
    """Relative error over all rows, then the median, 99th percentile and worst row."""
    got, want = got.double(), want.double()
    each = ((got - want).norm(dim=1) / want.norm(dim=1).clamp_min(1e-12)).nan_to_num(float("inf"))
    whole = (got - want).norm() / want.norm()
    return [float(x) for x in (whole, each.median(), each.quantile(0.99), each.max())]


def rows(tensor, sparse):
    tensor = tensor.float()
    return (tensor.squeeze(-1) if sparse else tensor.flatten(2)).transpose(1, 2).flatten(0, 1)


def compare():
    out = ARGS[0]
    calls = torch.load(f"{out}_calls.pt", map_location="cpu", weights_only=False)
    exact, rounded = (torch.load(f"{out}_{t}.pt", map_location="cpu") for t in ("float32", "bfloat16"))
    pairs = ("GPU to f32", "CPU bf16 to f32", "GPU to CPU bf16")
    say("sampler", "call", "block", *(f"{p} {m}" for p in pairs for m in ("all", "median", "p99", "worst")), sep="\t")
    for key, call in calls.items():
        if key not in exact or key not in rounded:
            say(*key, "MISSING: the CPU has not finished this call", sep="\t")
            continue
        sparse = call["kwargs"].get("trellis2_coords") is not None
        layers = [(name, call["blocks"][name], rounded[key]["blocks"][name], exact[key]["blocks"][name])
                  for name in call["blocks"]]
        ends = [rows(x, sparse) for x in (call["out"], rounded[key]["out"], exact[key]["out"])]
        for name, gpu, cpu, ref in layers + [("output", *ends)]:
            figures = error(gpu, ref) + error(cpu, ref) + error(gpu, cpu)
            say(*key, name, *(f"{x:.2e}" for x in figures), sep="\t")


if __name__ == "__main__":
    say("torch", torch.__version__, "kernel", os.uname().release)
    {"capture": capture, "mesh": capture, "latent": capture, "reference": reference, "compare": compare}[COMMAND]()
