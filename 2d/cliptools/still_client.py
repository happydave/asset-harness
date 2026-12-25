"""Cut out a still from a script that runs without NumPy: finds the keyer's interpreter and runs `cliptools.py still`.

    import still_client
    still_client.require()                         # before any GPU work
    still_client.cut("opaque.png", "sprite.png", "green")

The interpreter is `CLIPTOOLS_PYTHON` when set, else this folder's `.venv`. Standard library only.
"""
import json
import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEYS = ("magenta", "green", "blue")
TIMEOUT_S = 300


class CutoutError(Exception):
    """The keyer is missing, or refused the picture. The message is the keyer's own."""


def interpreter():
    return Path(os.environ.get("CLIPTOOLS_PYTHON") or HERE / ".venv" / "bin" / "python")


def require():
    """Raise unless the keyer can run. Call it before queueing anything."""
    py = interpreter()
    script = HERE / "cliptools.py"
    if not script.is_file():
        raise CutoutError(f"the still keyer is missing: {script}")
    try:
        r = subprocess.run([str(py), "-c", "import numpy, scipy, PIL"], capture_output=True, text=True, timeout=60)
        why = r.stderr.strip().splitlines()[-1:] if r.returncode else None
    except (OSError, subprocess.TimeoutExpired) as e:
        why = [str(e)]
    if why is not None:
        raise CutoutError(f"the still keyer cannot run with {py} ({' '.join(why)}). Set it up with: python3 -m venv {HERE}/.venv "
                          f"&& {HERE}/.venv/bin/pip install -r {HERE}/requirements.txt, or name an interpreter in CLIPTOOLS_PYTHON")


def cut(src, out, key, min_ring=None, strip_lean=False):
    """Write the cut-out of `src` to `out` and its report beside it; returns the report. Raises CutoutError on a refusal."""
    argv = [str(interpreter()), str(HERE / "cliptools.py"), "still", str(src), str(out), "--key", key]
    if min_ring is not None:
        argv += ["--min-ring", str(min_ring)]
    if strip_lean:
        argv.append("--strip-lean")
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CutoutError(f"{src}: the still keyer did not run: {e}")
    if r.returncode:
        raise CutoutError(r.stderr.strip() or f"{src}: the still keyer failed with status {r.returncode}")
    return json.loads(r.stdout)


def report_path(out):
    out = Path(out)
    return out.with_name(out.stem + ".cutout.json")
