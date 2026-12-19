#!/usr/bin/env python3
"""The live check for rocm_proj_guard (WI 3334), in the ComfyUI container on the card.

    cd /opt/comfyui && python /opt/lane/test_rocm_proj_guard_live.py guarded|control

Loads the checkout's custom nodes the way the server does, then gives Pixal3D's own two functions voxels either side of
524,288 and compares each with fp64 on the CPU, as repro_gemm_sites.py does. `guarded` runs with no ROCM_PROJ_GUARD, as the
server does, and passes when no voxel is wrong. `control` sets it to 0 and passes when every count above 524,288 has
wrong voxels, from that one on, and no count at or below does. Exit 0 when the table is what the mode expects, 1 when not.
"""
import logging
import os
import sys

MODE = sys.argv[1] if len(sys.argv) > 1 else ""
if MODE not in ("guarded", "control"):
    sys.exit("usage: test_rocm_proj_guard_live.py guarded|control")
os.environ.pop("ROCM_PROJ_GUARD", None)
if MODE == "control":
    os.environ["ROCM_PROJ_GUARD"] = "0"
sys.argv = sys.argv[:1]
sys.path.insert(0, "/opt/comfyui")

import asyncio  # noqa: E402

import torch  # noqa: E402

import comfy.options  # noqa: E402
comfy.options.enable_args_parsing()
import folder_paths  # noqa: E402,F401
import nodes  # noqa: E402
import repro_batched as B  # noqa: E402
import repro_gemm_sites as R  # noqa: E402

LIMIT = 524_288
COUNTS = (44_586, LIMIT, LIMIT + 1, 884_736, 2_097_152)


class Lines(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


said = Lines()
guard_log = logging.getLogger("rocm_proj_guard")
guard_log.setLevel(logging.INFO)
guard_log.addHandler(said)
asyncio.run(nodes.init_extra_nodes(init_custom_nodes=True, init_api_nodes=False))

B.say("torch", torch.__version__, "hip", torch.version.hip, "device", torch.cuda.get_device_name(0))
for line in said.lines:
    B.say("guard log:", line)
want_line = f"rocm_proj_guard: {'active' if MODE == 'guarded' else 'inactive'}"
if not any(line.startswith(want_line) for line in said.lines):
    sys.exit(f"the guard's log has no line starting {want_line!r}; is rocm_proj_guard in custom_nodes?")

ok = True
B.say("function", "voxels", "wrong, call 1", "first wrong", "wrong, call 2", "first wrong", "calls agree")
with torch.inference_mode():
    for case in R.site_cases(torch.Generator().manual_seed(3334), {"moge": (), "tokens": COUNTS, "grid": (), "vertices": ()}):
        if len(case) == 2:
            sys.exit(f"not imported: {case}")
        kind, label, dtype, call, inputs, want = case
        rows, same, _ = R.measure(call, inputs, want, dtype, "cuda")
        B.say(kind, label, *rows[0][:2], *rows[1][:2], "yes" if same else "no")
        lost = max(int(label.split()[0]) - LIMIT, 0) if MODE == "control" else 0
        ok &= all(row[:2] == ((lost, LIMIT) if lost else (0, "-")) for row in rows)
B.say(f"{MODE}: the table is {'as expected' if ok else 'NOT as expected'}")
sys.exit(0 if ok else 1)
