#!/usr/bin/env python3
"""The live check for the ROCm batched-product guard (WI 3278), in the ComfyUI container on the card.

    cd /opt/comfyui && python /opt/lane/test_rocm_bmm_guard_live.py guarded|control

Loads the checkout's custom nodes the way the server does, then makes the einsums `qem_decimate` and `remesh` make,
through each module's own `torch`, at batches either side of 65,536, on the GPU, and compares every row with the CPU.
`guarded` runs with no ROCM_BMM_GUARD, as the server does, and passes when no row is wrong. `control` sets it to 0 and
passes when every batch above 65,536 has wrong rows and none at or below does: that is the defect the guard is for.
A row is wrong when a value is not finite or is off by more than 1e-3 of the larger of 1 and the row's largest value.
Exit 0 when the table is what the mode expects, 1 when it is not.
"""
import logging
import os
import sys

MODE = sys.argv[1] if len(sys.argv) > 1 else ""
if MODE not in ("guarded", "control"):
    sys.exit("usage: test_rocm_bmm_guard_live.py guarded|control")
if MODE == "guarded":
    os.environ.pop("ROCM_BMM_GUARD", None)
else:
    os.environ["ROCM_BMM_GUARD"] = "0"
sys.argv = sys.argv[:1]
sys.path.insert(0, "/opt/comfyui")

import asyncio  # noqa: E402

import torch  # noqa: E402

import comfy.options  # noqa: E402
comfy.options.enable_args_parsing()
import folder_paths  # noqa: E402,F401
import nodes  # noqa: E402

LIMIT = 65536
BATCHES = (65535, 65536, 65537, 1_048_577, 5_000_000)


class Lines(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


said = Lines()
guard_log = logging.getLogger("rocm_bmm_guard")
guard_log.setLevel(logging.INFO)
guard_log.addHandler(said)
asyncio.run(nodes.init_extra_nodes(init_custom_nodes=True, init_api_nodes=False))
from comfy_extras.mesh3d.postprocess import qem_decimate, remesh  # noqa: E402

print("torch", torch.__version__, "hip", torch.version.hip, "device", torch.cuda.get_device_name(0), flush=True)
for line in said.lines:
    print("guard log:", line, flush=True)
want_line = "rocm_bmm_guard: active" if MODE == "guarded" else "rocm_bmm_guard: inactive"
if not any(line.startswith(want_line) for line in said.lines):
    sys.exit(f"the guard's log has no line starting {want_line!r}; is rocm_bmm_guard in custom_nodes?")


def operands(form, batch):
    if form == "ei,eij,ej->e":
        v, q = torch.randn(batch, 4), torch.randn(batch, 4, 4)
        return v, q, v
    n = torch.randn(batch, 12, 3)
    return (n, n) if form == "vec,ved->vcd" else (torch.randn(batch, 12), n)


CASES = (("ei,eij,ej->e", "qem_decimate", qem_decimate), ("vec,ved->vcd", "remesh", remesh),
         ("ve,vec->vc", "remesh", remesh))
ok = True
print("form", "module", "batch", "wrong rows", "first wrong", "largest difference in right rows", sep="\t", flush=True)
for form, name, module in CASES:
    for batch in BATCHES:
        cpu = operands(form, batch)
        want = torch.einsum(form, *(x.double() for x in cpu)).reshape(batch, -1)
        got = module.torch.einsum(form, *(x.cuda() for x in cpu)).cpu().double().reshape(batch, -1)
        off = (got - want).abs()
        wrong = ~torch.isfinite(got).all(1) | (off > 1e-3 * want.abs().amax(1, keepdim=True).clamp_min(1)).any(1)
        right_off = off[~wrong].max().item() if (~wrong).any() else float("nan")
        first = int(wrong.nonzero()[0]) if wrong.any() else "-"
        print(form, name, batch, int(wrong.sum()), first, f"{right_off:.2e}", sep="\t", flush=True)
        expect_wrong = MODE == "control" and batch > LIMIT
        ok &= bool(wrong.any()) == expect_wrong
        del cpu, want, got, off
        torch.cuda.empty_cache()
print(f"{MODE}: the table is {'as expected' if ok else 'NOT as expected'}", flush=True)
sys.exit(0 if ok else 1)
