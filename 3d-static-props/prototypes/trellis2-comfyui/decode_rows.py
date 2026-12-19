#!/usr/bin/env python3
"""Decodes a saved TRELLIS.2 shape latent, prints the products it made by shape, then the vertex count of plain runs (WI 3334).

    cd /opt/comfyui && python /opt/lane/decode_rows.py LATENT.pt RUNS [--guard-off] [--COMFYUI-FLAG ...]

The checkout's custom nodes are loaded as the server loads them, rocm_gemm_guard included; --guard-off sets
ROCM_GEMM_GUARD=0. `--cpu` with `--fp32-vae` gives the CPU's reference count. The first decode runs under a recorder and
its count is printed too. Exit 0: the table is the result, right or wrong.
"""
import collections
import os
import re
import sys


def by_shape(seen):
    """{(product, inner, columns): (calls, most rows)} of repro_gemm_sites.Products' lines, and the lines in any other form,
    convolutions left out."""
    found, others = collections.defaultdict(list), collections.Counter()
    for line in seen:
        if match := re.fullmatch(r"(\w+) (?:\d+ @ )?(\d+)x(\d+) @ \d+x(\d+)", line):
            name, rows, inner, columns = match.groups()
            found[name, int(inner), int(columns)].append(int(rows))
        elif "conv" not in line:
            others[line] += 1
    return {shape: (len(rows), max(rows)) for shape, rows in found.items()}, others


def main():
    off = "--guard-off" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--guard-off"]
    latent, runs = [a for a in args if not a.startswith("--")]
    sys.argv = sys.argv[:1] + [a for a in args if a.startswith("--")]
    os.environ.pop("ROCM_GEMM_GUARD", None)
    if off:
        os.environ["ROCM_GEMM_GUARD"] = "0"
    sys.path.insert(0, os.getcwd())
    import comfy.options
    comfy.options.enable_args_parsing()
    import asyncio
    import torch
    import folder_paths  # noqa: F401
    import nodes
    import comfy.ldm.trellis2.vae as decoder
    from comfy_extras import nodes_trellis2
    import repro_batched as B
    import repro_gemm_sites as R

    asyncio.run(nodes.init_extra_nodes(init_custom_nodes=True, init_api_nodes=False))
    vae = nodes.VAELoader().load_vae("trellis_2_shape_vae_bf16.safetensors")[0]
    B.say("device", vae.device, "precision", B.name(vae.vae_dtype), "torch", torch.__version__)
    B.say("guarded", *(f"{name}: {'yes' if hasattr(getattr(decoder, name), 'rocm_gemm_guard_original') else 'no'}"
                       for name in ("SparseLinear", "SparseConvNeXtBlock3d")))
    samples = torch.load(latent, map_location="cpu", weights_only=False)

    def decode():
        with torch.inference_mode():
            out = nodes_trellis2.VaeDecodeShapeTrellis.execute(samples, vae)
        vertices = (out.args[0] if hasattr(out, "args") else out[0]).vertices
        vertices = vertices[0] if vertices.dim() == 3 else vertices
        return vertices.shape[0], int((~torch.isfinite(vertices)).any(1).sum())

    with R.Products() as products:
        recorded = decode()
    B.say("product", "inner", "columns", "calls", "most rows")
    found, others = by_shape(products.seen)
    for (name, inner, columns), (calls, rows) in sorted(found.items(), key=lambda item: -item[1][1]):
        B.say(name, inner, columns, calls, rows)
    for line, calls in others.items():
        B.say("other", line, calls)
    B.say("run", "vertices", "not finite")
    B.say("recorded", *recorded)
    for run in range(1, int(runs) + 1):
        B.say(run, *decode())
    B.say("finished")


if __name__ == "__main__":
    main()
