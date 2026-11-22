#!/usr/bin/env python3
"""Headless check that the OBS page loads an avatar and drives it from a camera, before a person sits down.

  python3 drive_check.py --vrm tmp/live/raccoon_glasses.vrm --camera tmp/live/face.y4m [--expect-still]

Paths are relative to the asset-harness root, which is served on loopback. Chromium takes the y4m file as
its webcam. The check passes when the HUD reports a face and every ARKit name matched, the tracker reports a
jawOpen above 0.3, and the avatar's frame at the highest jawOpen differs from the frame at the lowest.
`--expect-still` inverts the last two, for a camera that never moves.
"""
import argparse
import base64
import functools
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]                                     # asset-harness
sys.path[:0] = [str(HERE.parent / "vrm_gate"), str(HERE.parent)]
from browser import _Pipe                                  # noqa: E402
import arkit52                                             # noqa: E402

JAW_SEEN, CHANGED_PIXELS = 0.3, 2000
AUTHORED = tuple(arkit52.STYLIZED_V1_AUTHORED)


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def _eval(pipe, session, expr):
    return pipe.call("Runtime.evaluate", {"expression": expr, "returnByValue": True}, session) \
        .get("result", {}).get("value")


def _shot(pipe, session):
    data = pipe.call("Page.captureScreenshot", {"format": "png"}, session)["data"]
    return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")


def run(vrm, camera, seconds):
    handler = functools.partial(_Quiet, directory=str(ROOT))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = (f"http://127.0.0.1:{server.server_address[1]}/rigged-avatars/prototypes/obs_page/index.html"
           f"?vrm=/{vrm}&delegate=CPU")
    cmd_r, cmd_w = os.pipe()
    rep_r, rep_w = os.pipe()

    def wire():
        os.dup2(cmd_r, 3)
        os.dup2(rep_w, 4)
    profile = tempfile.mkdtemp(prefix="drive_check_")
    proc = subprocess.Popen(
        ["chromium", "--headless=new", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
         "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
         f"--use-file-for-fake-video-capture={ROOT / camera}", "--window-size=1280,800",
         f"--user-data-dir={profile}", "--remote-debugging-pipe", "about:blank"],
        preexec_fn=wire, close_fds=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(cmd_r)
    os.close(rep_w)
    seen = {"hud": "", "samples": []}
    try:
        pipe = _Pipe(cmd_w, rep_r)
        target = pipe.call("Target.createTarget", {"url": url})["targetId"]
        session = pipe.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(0.4)
            seen["hud"] = _eval(pipe, session, "(document.getElementById('hud')||{}).innerText||''") or ""
            pair = _eval(pipe, session, "JSON.stringify([window.__scores || {}, Object.fromEntries("
                                        "Object.keys(window.__scores || {}).map(n => [n, window.__avatarValue ? "
                                        "window.__avatarValue(n) : null]))])")
            scores, avatar = json.loads(pair or "[{}, {}]")
            if not scores:
                continue
            seen["samples"].append((scores, avatar, _shot(pipe, session)))
        try:
            pipe.call("Browser.close")
        except RuntimeError:
            pass
    finally:
        os.close(cmd_w)
        os.close(rep_r)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
        server.shutdown()
    return seen


def changed(a, b):
    """Pixels that differ by more than 30 levels in the middle of the frame, where the avatar is."""
    w, h = a.size
    box = (int(w * 0.3), int(h * 0.15), int(w * 0.7), int(h * 0.85))
    d = ImageChops.difference(a.crop(box), b.crop(box)).convert("L")
    return sum(1 for p in d.getdata() if p > 30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vrm", required=True)
    ap.add_argument("--camera", required=True)
    ap.add_argument("--seconds", type=float, default=45)
    ap.add_argument("--expect-still", action="store_true")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    s = run(a.vrm, a.camera, a.seconds)
    hud = re.sub(r"[ \t]+", " ", s["hud"])
    rows = []

    def row(name, ok, detail):
        rows.append(ok)
        print(f"  [{'PASS' if ok else 'FAIL'}] {name} — {detail}")
    samples = s["samples"]
    m = re.search(r"clips (\d+) of 51", hud)
    matched = int(m.group(1)) if m else 0
    row("the page sees a face", bool(samples), f"{len(samples)} samples with tracker scores")
    row("all 51 ARKit names match the avatar's expressions", matched == 51 and "unmatched none" in hud,
        f"{matched} matched; " + (re.search(r"unmatched [^\n]*", hud) or [""])[0])
    off = [abs(sc[n] - av[n]) for sc, av, _ in samples for n in AUTHORED if n in sc and av.get(n) is not None]
    row("the avatar carries the tracker's score on every authored clip", bool(off) and max(off) < 0.05,
        f"{len(off)} values compared, worst difference {max(off) if off else 0:.3f}")
    swing = {n: max(sc.get(n, 0) for sc, _, _ in samples) - min(sc.get(n, 0) for sc, _, _ in samples)
             for n in AUTHORED} if samples else {}
    name = max(swing, key=swing.get) if swing else None
    if a.expect_still:
        row("a still camera swings no authored clip by 0.3", not swing or swing[name] < JAW_SEEN,
            f"largest swing {name} {swing.get(name, 0):.2f}")
    else:
        hi = max(samples, key=lambda t: t[0].get(name, 0)) if name else None
        lo = min(samples, key=lambda t: t[0].get(name, 0)) if name else None
        diff = changed(hi[2], lo[2]) if hi else 0
        row("an authored clip swings by more than 0.3", bool(name) and swing[name] > JAW_SEEN,
            f"largest swing {name} {swing.get(name, 0):.2f}")
        row("the avatar's frame changes with it", bool(name) and swing[name] > JAW_SEEN and diff > CHANGED_PIXELS,
            f"{diff} pixels changed between {name} {lo[0].get(name, 0):.2f} and {hi[0].get(name, 0):.2f}"
            if hi else "no samples")
        s["jaw_hi"], s["jaw_lo"] = (None, hi[2] if hi else None), (None, lo[2] if lo else None)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        for k in ("jaw_hi", "jaw_lo"):
            if s.get(k) and s[k][1]:
                s[k][1].save(a.out / f"{k.replace('jaw_', 'swing_')}.png")
        (a.out / "hud.txt").write_text(s["hud"])
    print(f"drive_check: {'PASS' if all(rows) else 'FAIL'}")
    return 0 if all(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
