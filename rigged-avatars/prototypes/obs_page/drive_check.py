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
                                        "Object.keys(window.__driven || {}).map(n => [n, [window.__driven[n], "
                                        "window.__avatarValue(n)]]))])")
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


CAL_SCRIPT = """
(() => {
  const C = window.__calib, out = {};
  C.clear('drive_check');
  const rest = {eyeBlinkLeft: 0.05, jawOpen: 0.02, browDownLeft: 0.0, mouthSmileLeft: 0.4};
  const peak = {eyeBlinkLeft: 0.60, jawOpen: 0.30, browDownLeft: 0.25, mouthSmileLeft: 0.4};
  C.begin(0);
  for (let i = 0; i < 20; i++) C.observe(rest, 'relax');
  for (let i = 0; i < 20; i++) C.observe(Object.fromEntries(Object.entries(peak).map(([n, v]) => [n, v * (0.9 + 0.005 * i)])), 'eyes');
  out.channels = C.finish();
  out.blink_hi = window.__shaped('eyeBlinkLeft', 0.58);
  out.blink_lo = window.__shaped('eyeBlinkLeft', 0.06);
  out.jaw = window.__shaped('jawOpen', 0.15);
  out.brow = window.__shaped('browDownLeft', 0.22);
  out.raw = window.__shaped('mouthSmileLeft', 0.40);
  const kept = JSON.stringify(C.range);
  C.save('drive_check'); C.range = {}; C.load('drive_check');
  out.persisted = JSON.stringify(C.range) === kept;
  out.driven = window.__drive({eyeBlinkLeft: 0.58}).eyeBlinkLeft;
  C.clear('drive_check');
  out.uncalibrated_blink = window.__shaped('eyeBlinkLeft', 0.58);
  return JSON.stringify(out);
})()
"""


def calibration_rows(seconds):
    """Synthetic glasses-wearer scores through the page's own calibration, then the guided UI on `k`."""
    handler = functools.partial(_Quiet, directory=str(ROOT))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = (f"http://127.0.0.1:{server.server_address[1]}/rigged-avatars/prototypes/obs_page/index.html"
           f"?vrm=/tmp/live/raccoon_glasses.vrm&delegate=CPU&cal=drive_check_ui")
    cmd_r, cmd_w = os.pipe()
    rep_r, rep_w = os.pipe()

    def wire():
        os.dup2(cmd_r, 3)
        os.dup2(rep_w, 4)
    proc = subprocess.Popen(
        ["chromium", "--headless=new", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
         "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
         f"--use-file-for-fake-video-capture={ROOT / 'tmp/live/still.y4m'}", "--window-size=1280,800",
         f"--user-data-dir={tempfile.mkdtemp(prefix='drive_check_')}", "--remote-debugging-pipe", "about:blank"],
        preexec_fn=wire, close_fds=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(cmd_r)
    os.close(rep_w)
    res, prompts, hud = {}, [], ""
    try:
        pipe = _Pipe(cmd_w, rep_r)
        target = pipe.call("Target.createTarget", {"url": url})["targetId"]
        session = pipe.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        end = time.monotonic() + seconds
        while time.monotonic() < end and not _eval(pipe, session, "!!(window.__drive && window.__avatarValue && "
                                                                   "window.__avatarValue('jawOpen') !== null)"):
            time.sleep(0.5)
        res = json.loads(_eval(pipe, session, CAL_SCRIPT) or "{}")
        for kind in ("keyDown", "keyUp"):
            pipe.call("Input.dispatchKeyEvent", {"type": kind, "key": "k", "text": "k" if kind == "keyDown" else "",
                                                 "code": "KeyK", "windowsVirtualKeyCode": 75}, session)
        stop = time.monotonic() + 20
        while time.monotonic() < stop:
            time.sleep(0.5)
            prompts.append(_eval(pipe, session, "(document.getElementById('calib')||{}).textContent||''") or "")
            hud = _eval(pipe, session, "(document.getElementById('hud')||{}).innerText||''") or ""
            if prompts[-1].startswith("calibrated"):
                break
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
    g = lambda k: res.get(k, -1)
    return [
        ("calibration ranged the moving channels and left the still one raw", g("channels") == 3, f"{g('channels')} channels"),
        ("a glasses-short blink (0.58 of a 0.60 peak) closes fully", g("blink_hi") >= 0.95, f"{g('blink_hi'):.3f}"),
        ("an open eye (0.06) stays open", g("blink_lo") <= 0.05, f"{g('blink_lo'):.3f}"),
        ("half of the calibrated jaw range (0.15) reads as a clear mouth", g("jaw") >= 0.6, f"{g('jaw'):.3f}"),
        ("brows-down at 0.22 of a 0.25 peak drives the shape", g("brow") >= 0.8, f"{g('brow'):.3f}"),
        ("an uncalibrated channel passes through unchanged", abs(g("raw") - 0.40) < 1e-6, f"{g('raw'):.3f}"),
        ("without calibration the same blink stays short of closed", 0 <= g("uncalibrated_blink") < 0.95,
         f"{g('uncalibrated_blink'):.3f}"),
        ("a profile survives save, clear and load", res.get("persisted") is True, str(res.get("persisted"))),
        ("the real drive path puts the shaped blink on the avatar", g("driven") >= 0.95, f"{g('driven'):.3f}"),
        ("pressing k runs the guided phases to a saved calibration",
         any(p.startswith("1/6") for p in prompts) and any(p.startswith("calibrated") for p in prompts)
         and 'profile "drive_check_ui"' in hud,
         f"prompts seen: {sorted(set(p.split('  ')[0] for p in prompts if p))[:8]}"),
    ]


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
    ap.add_argument("--calibration", action="store_true", help="test the calibration layer instead")
    a = ap.parse_args()
    if a.calibration:
        rows = calibration_rows(a.seconds)
        for name, ok, detail in rows:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name} — {detail}")
        ok = all(r[1] for r in rows)
        print(f"drive_check --calibration: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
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
    off = [abs(av[n][0] - av[n][1]) for sc, av, _ in samples for n in AUTHORED
           if n in av and av[n][1] is not None]
    row("the avatar carries what the page drove on every authored clip", bool(off) and max(off) < 0.05,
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
