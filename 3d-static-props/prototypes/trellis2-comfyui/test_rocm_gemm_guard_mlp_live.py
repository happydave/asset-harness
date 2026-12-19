#!/usr/bin/env python3
"""The live check for the ConvNeXt blocks' split in rocm_gemm_guard (WI 3334), in the ComfyUI container on the card.

    cd /opt/comfyui && python /opt/lane/test_rocm_gemm_guard_mlp_live.py guarded|control

Loads the checkout's custom nodes the way the server does, builds TRELLIS.2's own block of 128 channels, and gives its `mlp`
made-up rows, compared with fp64 on the CPU. The rows are one prime-sized block repeated, as in repro_gemm_sites.py's
`long_layers`. `guarded` runs with no ROCM_GEMM_GUARD, as the server does, and passes when no row is wrong. `control` sets it to 0
and passes when the rows past each limit are wrong and no other. Exit 0 when the table is what the mode expects, 1 when not.
"""
import os
import sys

MODE = sys.argv[1] if len(sys.argv) > 1 else ""
if MODE not in ("guarded", "control"):
    sys.exit("usage: test_rocm_gemm_guard_mlp_live.py guarded|control")
os.environ.pop("ROCM_GEMM_GUARD", None)
if MODE == "control":
    os.environ["ROCM_GEMM_GUARD"] = "0"
sys.argv = sys.argv[:1]
sys.path.insert(0, "/opt/comfyui")

import asyncio  # noqa: E402

import torch  # noqa: E402

import comfy.options  # noqa: E402
comfy.options.enable_args_parsing()
import folder_paths  # noqa: E402,F401
import nodes  # noqa: E402
import comfy.ldm.trellis2.vae as decoder  # noqa: E402
import repro_batched as B  # noqa: E402
import repro_gemm_sites as R  # noqa: E402

BLOCK = 65_521
# Precision, rows, and the first row the unguarded card leaves unwritten.
CASES = ((R.FP16, 2_097_152, None), (R.FP16, 4_194_305, 4_194_304), (R.BF16, 2_097_152, None), (R.BF16, 4_194_305, 4_194_304),
         (R.FP32, 524_288, None), (R.FP32, 1_577_827, 524_288))

asyncio.run(nodes.init_extra_nodes(init_custom_nodes=True, init_api_nodes=False))
guarded = hasattr(decoder.SparseConvNeXtBlock3d, "rocm_gemm_guard_original")
B.say("torch", torch.__version__, "hip", torch.version.hip, "device", torch.cuda.get_device_name(0), "block guarded", guarded, "chunks",
      getattr(decoder.SparseConvNeXtBlock3d, "rocm_gemm_guard", "none"))
if guarded != (MODE == "guarded"):
    sys.exit(f"the block is {'' if guarded else 'not '}guarded; is rocm_gemm_guard in custom_nodes?")

ok = True
generator = torch.Generator().manual_seed(3334)
B.say("precision", "rows", "wrong, call 1", "first wrong", "wrong, call 2", "first wrong")
with torch.inference_mode():
    for dtype, rows, limit in CASES:
        block = decoder.SparseConvNeXtBlock3d(128)
        for value in block.mlp.parameters():
            value.copy_(torch.randn(value.shape, generator=generator) / 8)
        some = torch.randn(BLOCK, 128, generator=generator).to(dtype)
        mlp = block.to(dtype).mlp
        first, second = mlp[0], mlp[2]
        hidden = torch.nn.functional.silu(some.double() @ first.weight.double().T + first.bias.double())
        want = hidden @ second.weight.double().T + second.bias.double()
        mlp = block.to("cuda").mlp
        there = some.to("cuda").repeat(-(-rows // BLOCK), 1)[:rows].clone()
        found = []
        for _ in range(2):
            if not R.fill_free_memory("cuda", rows * (512 + 128), dtype):
                sys.exit("new tensors do not come from the memory filled with NaN")
            got, wrong, start = mlp(there), 0, None
            for at in range(0, rows, BLOCK):
                piece = got[at:at + BLOCK]
                bad = R.judge(piece, want[:len(piece)], R.TOLERANCE[dtype])
                wrong += bad[0]
                if bad[0] and start is None:
                    start = at + bad[1]
            found.append((wrong, start))
            del got, piece
        B.say(B.name(dtype), rows, *found[0], *found[1])
        expected = (rows - limit, limit) if MODE == "control" and limit is not None else (0, None)
        ok &= found == [expected] * 2
        del there, mlp, block
B.say(f"{MODE}: the table is {'as expected' if ok else 'NOT as expected'}")
sys.exit(0 if ok else 1)
