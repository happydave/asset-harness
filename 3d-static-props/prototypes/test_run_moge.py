#!/usr/bin/env python3
"""Tests for run_moge.py's size limit, plain `python3 test_run_moge.py`. Needs Pillow and requests; nothing is sent."""
import io
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_moge as M  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


for width, height, fits in ((512, 512, True), (724, 724, True), (1024, 512, True), (512, 1024, True), (524_288, 1, True),
                            (524_289, 1, False), (725, 725, False), (1024, 513, False), (1024, 1024, False)):
    check(f"{width} x {height}: {'taken' if fits else 'refused'}", (M.too_large(width, height) is None) is fits)

check("1024 x 1024 on another card: taken", M.too_large(1024, 1024, other_card=True) is None)

sent = []
M.upload_image = lambda server, path: sent.append(path.name) or path.name
M.queue = lambda server, graph: sent.append(graph["2"]["inputs"]["image"]) or "id"
M.wait = lambda server, pid: {}
M.download = lambda server, hist, out: []
with tempfile.TemporaryDirectory() as folder:
    for name, size, flags, code, want in (("small.png", (1024, 512), [], None, ["small.png"] * 2),
                                          ("large.png", (1024, 513), ["--other-card"], None, ["large.png"] * 2),
                                          ("large.png", (1024, 513), ["--server", "http://gtr:8188"], 2, [])):
        path = Path(folder, name)
        Image.new("RGB", size).save(path)
        sys.argv, got = ["run_moge.py", "--image", str(path), *flags], None
        sent.clear()
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            try:
                M.main()
            except SystemExit as e:
                got = e.code
        check(f"{name} {' '.join(flags)}: exit {code}, {'queued' if want else 'nothing uploaded'}", got == code and sent == want, (got, sent))
check("the refusal says what fits and names the flag", "724 x 724 fits" in err.getvalue() and "Or add --other-card" in err.getvalue(), err.getvalue())

print(f"{len(FAILS)} failed" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
