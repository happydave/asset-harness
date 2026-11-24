#!/usr/bin/env python3
"""Headless check that the OBS page loads an avatar and drives it from a camera, before a person sits down.

  python3 drive_check.py --vrm tmp/live/raccoon_glasses.vrm --camera tmp/live/face.y4m [--expect-still]
  python3 drive_check.py --vrm tmp/live/raccoon_glasses.vrm --camera tmp/live/still.y4m --calibration
  python3 drive_check.py --vrm tmp/live/raccoon_glasses.vrm --mic [CLIP ...]

Paths are relative to the asset-harness root, which is served on loopback. Chromium takes the y4m file as
its webcam. The check passes when the HUD reports a face and every ARKit name matched, the tracker reports a
jawOpen above 0.3, and the avatar's frame at the highest jawOpen differs from the frame at the lowest.
`--expect-still` inverts the last two, for a camera that never moves. `--calibration` tests the camera
calibration and response curves; `--mic` tests the microphone path with WAV clips from `make_test_speech.py`
as the microphone (default `tmp/live/speech.wav` and `tmp/live/tts.wav`).
"""
import argparse
import base64
import contextlib
import functools
import http.server
import io
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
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
           f"?vrm=/{vrm}&delegate=CPU&mic=off")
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
           f"?vrm=/tmp/live/raccoon_glasses.vrm&delegate=CPU&cal=drive_check_ui&mic=off")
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


@contextlib.contextmanager
def _browser(query, camera, audio=None, deny_mic=False):
    """Serve the tree on loopback and open the page in headless Chromium with a fake camera (and microphone);
    yields (pipe, session). Each launch has a fresh profile, so no calibration carries over."""
    handler = functools.partial(_Quiet, directory=str(ROOT))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = (f"http://127.0.0.1:{server.server_address[1]}/rigged-avatars/prototypes/obs_page/index.html?{query}")
    cmd_r, cmd_w = os.pipe()
    rep_r, rep_w = os.pipe()

    def wire():
        os.dup2(cmd_r, 3)
        os.dup2(rep_w, 4)
    fake = [f"--use-file-for-fake-video-capture={ROOT / camera}"]
    if audio:
        fake.append(f"--use-file-for-fake-audio-capture={ROOT / audio}")
    proc = subprocess.Popen(
        ["chromium", "--headless=new", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
         # the fake UI grants every request, so a denial is set per permission instead
         *([] if deny_mic else ["--use-fake-ui-for-media-stream"]),
         "--use-fake-device-for-media-stream", *fake, "--window-size=1280,800",
         f"--user-data-dir={tempfile.mkdtemp(prefix='drive_check_')}", "--remote-debugging-pipe", "about:blank"],
        preexec_fn=wire, close_fds=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(cmd_r)
    os.close(rep_w)
    try:
        pipe = _Pipe(cmd_w, rep_r)
        target = pipe.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        session = pipe.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        if deny_mic:
            for name, setting in (("camera", "granted"), ("microphone", "denied")):
                pipe.call("Browser.setPermission", {"permission": {"name": name}, "setting": setting,
                                                    "origin": url.split("/rigged-avatars")[0]})
        pipe.call("Page.navigate", {"url": url}, session)
        yield pipe, session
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


def _await(pipe, session, expr):
    return pipe.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True},
                     session).get("result", {}).get("value")


def _key(pipe, session, key):
    for kind in ("keyDown", "keyUp"):
        pipe.call("Input.dispatchKeyEvent", {"type": kind, "key": key, "text": key if kind == "keyDown" else "",
                                             "code": "Key" + key.upper(), "windowsVirtualKeyCode": ord(key.upper())},
                  session)


def _mic_ready(pipe, session, seconds, log):
    """Wait for the avatar and a live microphone; a suspended audio context gets one key press, logged."""
    end, pressed = time.monotonic() + seconds, False
    while time.monotonic() < end:
        st = _eval(pipe, session, "window.__mic && window.__avatarValue && window.__avatarValue('jawOpen') !== null"
                                  " ? window.__mic.state : 'loading'")
        if st == "live":
            return True
        if st == "suspended" and not pressed:
            log.append("the audio context started suspended; pressed a key to resume it")
            _key(pipe, session, "q")
            pressed = True
        time.sleep(0.5)
    log.append(f"microphone not live after {seconds} s (state {st})")
    return False


OPEN, SHUT = 0.5, 0.05


def _pauses(clip):
    """The clip's length in seconds, and its pauses: runs of at least 0.5 s whose 20 ms windows all sit below
    -45 dBFS, counted around the loop (the tail's silence joins the head's)."""
    with wave.open(str(ROOT / clip)) as w:
        rate, n = w.getframerate(), w.getnframes()
        xs = [v / 32768 for v in struct.unpack(f"<{n}h", w.readframes(n))]
    win = rate // 50
    quiet = [math.sqrt(sum(x * x for x in xs[i:i + win]) / win) < 10 ** (-45 / 20) for i in range(0, n - win, win)]
    if all(quiet):
        return n / rate, 0
    k = quiet.index(False)
    quiet = quiet[k:] + quiet[:k]                          # start on sound, so no pause is split by the wrap
    runs, cur = 0, 0
    for q in quiet + [False]:
        if q:
            cur += 1
        else:
            runs, cur = runs + (cur >= 25), 0
    return n / rate, runs


def _cycles(jaws):
    n, opened = 0, False
    for j in jaws:
        if j >= OPEN:
            opened = True
        elif j <= SHUT and opened:
            n, opened = n + 1, False
    return n


BLEND_SCRIPT = """
(() => {
  const M = window.__mic, out = {};
  M.hold(0); out.cam_kept = window.__drive({jawOpen: 0.9}).jawOpen; out.cam_want = window.__shaped('jawOpen', 0.9);
  M.hold(0.6); out.mic_wins = window.__drive({jawOpen: 0.1}).jawOpen;
  out.smile = window.__drive({mouthSmileLeft: 0.8}).mouthSmileLeft; out.smile_want = window.__shaped('mouthSmileLeft', 0.8);
  M.hold(null);
  M.observe(-50, 'quiet'); for (let i = 0; i < 20; i++) { M.observe(-52 + i * 0.1, 'quiet'); M.observe(-24 + i * 0.1, 'talk'); }
  out.cal = M.finish();
  const kept = [M.floor, M.speech];
  M.floor = M.speech = 0; M.load(); out.loaded = M.floor === kept[0] && M.speech === kept[1] && M.calibrated;
  M.clear(); M.load(); out.cleared = !M.calibrated && M.floor === -55 && M.speech === -30;
  return JSON.stringify(out);
})()
"""


def mic_rows(vrm, speech_clips, seconds, out):
    """The microphone path: speech clips open and shut the jaw, room noise is gated by calibration, the guided
    flow refuses a calibration with no speech in it, and ?mic=off takes no audio."""
    rows, log = [], []

    def row(name, ok, detail):
        rows.append((name, ok, detail))
    base = f"vrm=/{vrm}&delegate=CPU"
    for clip in speech_clips:
        tag = Path(clip).stem
        with _browser(base + "&cal=drive_check_mic", "tmp/live/still.y4m", clip) as (pipe, session):
            if not _mic_ready(pipe, session, seconds, log):
                row(f"{tag}: the microphone goes live", False, "; ".join(log))
                continue
            length, pauses = _pauses(clip)
            recs = _await(pipe, session, f"window.__mic.trace({length:.1f})") or []
            jaws = [r["jaw"] for r in recs]
            n = len(jaws) or 1
            hi, lo = sum(j >= OPEN for j in jaws) / n, sum(j <= SHUT for j in jaws) / n
            row(f"{tag}: speech opens the jaw (>= {OPEN} in at least 20% of frames)", hi >= 0.2,
                f"{hi:.0%} of {len(jaws)} frames, peak level {max((r['db'] for r in recs), default=-120):.0f} dB")
            row(f"{tag}: the jaw shuts in the pauses (<= {SHUT} in at least 20% of frames)", lo >= 0.2, f"{lo:.0%}")
            row(f"{tag}: the jaw shuts in every pause of one loop but a boundary one ({pauses} of at least 0.5 s)",
                pauses >= 4 and _cycles(jaws) >= pauses - 1, f"{_cycles(jaws)} open-then-shut cycles in {length:.1f} s")
            bad = [r for r in recs if r["avatar"] is None or abs(r["avatar"] - max(r["cam"], r["jaw"])) > 0.01]
            row(f"{tag}: the avatar's jaw is the larger of camera and microphone on every frame", recs and not bad,
                f"{len(recs) - len(bad)} of {len(recs)} frames")
            if out:
                _key(pipe, session, "h")                   # the HUD and the tracker view cover the face
                _key(pipe, session, "v")
                shots = {}
                stop = time.monotonic() + 15
                while time.monotonic() < stop and len(shots) < 2:
                    j = _eval(pipe, session, "window.__mic.jaw")
                    k = "open" if j >= OPEN else "shut" if j <= SHUT else None
                    if k and k not in shots:
                        shots[k] = _shot(pipe, session)
                    time.sleep(0.05)
                for k, im in shots.items():
                    im.save(out / f"mic_{tag}_{k}.png")
            if clip == speech_clips[0]:
                b = json.loads(_eval(pipe, session, BLEND_SCRIPT) or "{}")
                g = lambda k: b.get(k, -1)
                row("a silent microphone leaves the camera's jaw (0.9)", abs(g("cam_kept") - g("cam_want")) < 1e-6,
                    f"{g('cam_kept'):.3f}, shaped camera {g('cam_want'):.3f}")
                row("a talking microphone opens past a nearly shut camera jaw", abs(g("mic_wins") - 0.6) < 1e-6,
                    f"{g('mic_wins'):.3f}")
                row("smiles stay the camera's while the microphone is open", abs(g("smile") - g("smile_want")) < 1e-6,
                    f"{g('smile'):.3f}, shaped camera {g('smile_want'):.3f}")
                row("a microphone profile survives save and load, and clear restores the defaults",
                    b.get("cal", {}).get("ok") is True and b.get("loaded") is True and b.get("cleared") is True,
                    f"calibration {b.get('cal')}, loaded {b.get('loaded')}, cleared {b.get('cleared')}")

    with _browser(base + "&cal=drive_check_room", "tmp/live/still.y4m", "tmp/live/room.wav") as (pipe, session):
        if _mic_ready(pipe, session, seconds, log):
            before = [r["jaw"] for r in _await(pipe, session, "window.__mic.trace(5)") or []]
            share = sum(j >= 0.2 for j in before) / (len(before) or 1)
            row("control: uncalibrated, room noise at -40 dBFS opens the jaw (>= 0.2 in half the frames)",
                share >= 0.5, f"{share:.0%} of {len(before)} frames")
            res = json.loads(_await(pipe, session, """
              window.__mic.trace(2).then(recs => {
                const M = window.__mic;
                for (const r of recs) M.observe(r.db, 'quiet');
                for (let i = 0; i < 40; i++) M.observe(-20, 'talk');
                return JSON.stringify(M.finish());
              })""") or "{}")
            after = [r["jaw"] for r in _await(pipe, session, "window.__mic.trace(5)") or []]
            # below floor + 6 dB the microphone contributes exactly nothing; without the margin, noise just
            # over the floor gives a few hundredths, which a "shut" threshold would pass
            moved = sum(j != 0 for j in after)
            row("calibrated on the room, the same noise leaves the jaw at exactly 0 on every frame",
                res.get("ok") is True and after and not moved,
                f"floor {res.get('floor', 0):.1f} dB; {moved} of {len(after)} frames above 0")
            stored = _eval(pipe, session, "localStorage.getItem('obs_page.mic.drive_check_room')")
            _key(pipe, session, "m")
            prompts, stop = [], time.monotonic() + 14
            while time.monotonic() < stop:
                prompts.append(_eval(pipe, session, "(document.getElementById('micprompt')||{}).textContent||''") or "")
                if "failed" in prompts[-1] or prompts[-1].startswith("mic calibrated"):
                    break
                time.sleep(0.3)
            kept = _eval(pipe, session, "localStorage.getItem('obs_page.mic.drive_check_room')") == stored
            last = prompts[-1] if prompts else ""
            row("m with no speech: quiet, then talk prompts, then a refusal naming the dB gap; calibration kept",
                any(p.startswith("mic 1/2") for p in prompts) and any(p.startswith("mic 2/2") for p in prompts)
                and re.search(r"speech only -?[\d.]+ dB above the room", last) is not None and kept,
                f"last prompt: {last!r}; stored calibration unchanged: {kept}")
        else:
            row("room: the microphone goes live", False, "; ".join(log))

    with _browser(base + "&mic=off", "tmp/live/still.y4m", "tmp/live/room.wav") as (pipe, session):
        end = time.monotonic() + seconds
        hud = ""
        while time.monotonic() < end and "mic" not in hud:
            time.sleep(0.5)
            hud = _eval(pipe, session, "(document.getElementById('hud')||{}).innerText||''") or ""
        st = json.loads(_eval(pipe, session, "JSON.stringify([window.__mic?.state, window.__mic?.tracks])") or "[]")
        row("?mic=off takes no audio track and says so on the HUD",
            st == ["off", 0] and re.search(r"mic\s+off \(\?mic=off\)", hud) is not None, f"state/tracks {st}")
    with _browser(base, "tmp/live/face.y4m", "tmp/live/speech.wav", deny_mic=True) as (pipe, session):
        end, st, hud, driven = time.monotonic() + seconds, None, "", 0
        while time.monotonic() < end:
            time.sleep(0.5)
            st = _eval(pipe, session, "window.__mic?.state")
            hud = _eval(pipe, session, "(document.getElementById('hud')||{}).innerText||''") or ""
            driven = _eval(pipe, session, "Object.keys(window.__driven || {}).length") or 0
            if st == "error" and "face YES" in re.sub(r"[ \t]+", " ", hud) and driven:
                break
        # face YES and the driven clips keep their last values when tracking stops; the detection rate does not
        time.sleep(2.5)
        hud = _eval(pipe, session, "(document.getElementById('hud')||{}).innerText||''") or ""
        m = re.search(r"detect\s+([\d.]+)/s", hud)
        rate = float(m.group(1)) if m else 0.0
        row("a denied microphone is named on the HUD and the camera drives alone",
            st == "error" and re.search(r"mic\s+NotAllowedError", hud) is not None and driven > 0
            and "face YES" in re.sub(r"[ \t]+", " ", hud) and rate > 1,
            f"state {st}; {driven} clips driven; tracker {rate:.1f}/s after the error; HUD mic line: "
            f"{(re.search(r'(?m)^mic\s[^\n]*', hud) or [''])[0][:80]!r}")
    for line in log:
        print("  note:", line)
    return rows


def changed(a, b):
    """Pixels that differ by more than 30 levels in the middle of the frame, where the avatar is."""
    w, h = a.size
    box = (int(w * 0.3), int(h * 0.15), int(w * 0.7), int(h * 0.85))
    d = ImageChops.difference(a.crop(box), b.crop(box)).convert("L")
    return sum(1 for p in d.getdata() if p > 30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vrm", required=True)
    ap.add_argument("--camera", help="the fake webcam (required except with --mic, which uses the still face)")
    ap.add_argument("--seconds", type=float, default=45)
    ap.add_argument("--expect-still", action="store_true")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--calibration", action="store_true", help="test the calibration layer instead")
    ap.add_argument("--mic", nargs="*", metavar="CLIP",
                    help="test the microphone path instead, with these speech clips (default tmp/live/speech.wav "
                         "and tmp/live/tts.wav, from make_test_speech.py)")
    a = ap.parse_args()
    if a.mic is not None:
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
        rows = mic_rows(a.vrm, a.mic or ["tmp/live/speech.wav", "tmp/live/tts.wav"], a.seconds, a.out)
        for name, ok, detail in rows:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name} — {detail}")
        ok = all(r[1] for r in rows)
        print(f"drive_check --mic: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    if a.calibration:
        rows = calibration_rows(a.seconds)
        for name, ok, detail in rows:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name} — {detail}")
        ok = all(r[1] for r in rows)
        print(f"drive_check --calibration: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    if not a.camera:
        ap.error("--camera is required")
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
