"""The live gate's command line: which arguments it keeps and which it hands to ComfyUI.

    python test_gate_flags.py        # in the lane's image with a checkout at /opt/comfyui; no GPU

Runs the gate as a child that cannot import torch, so nothing loads and no decode starts. The settings
line must still appear: it comes before anything loads.
"""
import os
import subprocess
import sys

GATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_trellis2_rocm_guard_live.py")
NO_TORCH = ("import runpy, sys; sys.modules['torch'] = None; sys.argv = sys.argv[1:]; "
            "runpy.run_path(sys.argv[0], run_name='__main__')")
FLAGS = ["--disable-mmap", "--disable-pinned-memory", "--disable-async-offload"]


def gate(*args):
    done = subprocess.run([sys.executable, "-c", NO_TORCH, GATE, "/nonexistent/latent.pt", *args],
                          capture_output=True, text=True, timeout=300)
    lines = [line for line in done.stdout.splitlines() if line.startswith("gate: ")]
    return done.returncode, lines[0] if lines else "", done.stderr


def flags_text(value):
    return f"disable_mmap {value} disable_pinned_memory {value} disable_async_offload {value}"


rc, line, err = gate(*FLAGS)
assert line.endswith(flags_text(True)), (rc, line, err[-500:])

rc, line, err = gate()
assert line.endswith(flags_text(False)), (rc, line, err[-500:])
assert "expected 6481922 tolerance 648 runs 2 " in line, line

rc, line, err = gate("5", FLAGS[0], "3")
assert "expected 5 tolerance 0 runs 3 disable_mmap True disable_pinned_memory False" in line, (rc, line, err[-500:])

rc, line, err = gate("--no-such-flag")
assert rc == 2 and not line and "--no-such-flag" in err, (rc, line, err[-500:])

print("gate flags: 4 cases passed")
