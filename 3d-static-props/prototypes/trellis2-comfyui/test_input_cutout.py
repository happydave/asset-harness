#!/usr/bin/env python3
"""Tests for input_cutout.py and the scripts that queue through it. Plain `python3 test_input_cutout.py`, no pytest.

Each script runs in this process against a stand-in server on loopback, which gives the input picture and refuses every
prompt after recording it, so nothing is generated. Needs Pillow.
"""
import contextlib
import io
import json
import random
import runpy
import struct
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import input_cutout as IC  # noqa: E402

FAILS = []
OWN_BASE = "http://127.0.0.1:7121"


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


def encoded(im, fmt="PNG", **kw):
    b = io.BytesIO()
    im.save(b, format=fmt, **kw)
    return b.getvalue()


def png(width, height, colour, rows, depth=8, interlace=0):
    """A PNG from already filtered rows, for the shapes Pillow will not write."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    head = struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, interlace)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


def filtered(im, kind):
    """The rows of an RGBA picture, each under one filter."""
    w, h = im.size
    raw, prev, rows = im.tobytes(), bytes(w * 4), []
    for y in range(h):
        row, out = raw[y * w * 4:(y + 1) * w * 4], bytearray([kind])
        for i, v in enumerate(row):
            a, b, c = (row[i - 4] if i >= 4 else 0), prev[i], (prev[i - 4] if i >= 4 else 0)
            p = a + b - c
            near = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
            out.append((v - (0, a, b, (a + b) >> 1, near)[kind]) & 255)
        rows.append(bytes(out))
        prev = row
    return rows


def refusal(data):
    try:
        return IC.refusal(data)
    except Exception as e:  # noqa: BLE001 - a crash is a result here, not the suite's end
        return f"crashed: {type(e).__name__}"


def alpha_of(raw, *size):
    try:
        return b"".join(IC._alpha_rows(raw, *size))
    except IC.NotACutout as e:
        return str(e)


CUT = Image.new("RGBA", (40, 30), (0, 0, 0, 0))
CUT.paste((90, 80, 70, 255), (10, 8, 30, 22))


def test_refusal():
    check("a cut-out is accepted", IC.refusal(encoded(CUT)) is None, IC.refusal(encoded(CUT)))
    grey = CUT.convert("LA")
    check("a grey one with alpha is accepted", IC.refusal(encoded(grey)) is None, IC.refusal(encoded(grey)))
    rng = random.Random(3626)
    noisy = Image.frombytes("RGBA", (23, 17), bytes(rng.randrange(1, 256) for _ in range(23 * 17 * 4)))
    one = noisy.copy()
    one.putpixel((22, 16), (9, 9, 9, 0))
    for kind, name in enumerate(("none", "sub", "up", "average", "Paeth")):
        check(f"alpha is read exactly under the {name} filter",
              alpha_of(b"".join(filtered(noisy, kind)), 23, 17, 4) == noisy.getchannel("A").tobytes())
        check(f"one clear pixel, the last, is found under the {name} filter, and none where there is none",
              refusal(png(23, 17, 6, filtered(one, kind))) is None
              and "no transparent pixel" in (refusal(png(23, 17, 6, filtered(noisy, kind))) or ""))
    for what, data, needle in (
            ("an RGB PNG", encoded(CUT.convert("RGB")), "RGB PNG with no alpha"),
            ("a grey PNG", encoded(CUT.convert("L")), "grey PNG with no alpha"),
            ("a palette PNG, even with a clear colour", encoded(CUT.convert("RGB").convert("P"), transparency=0), "palette PNG"),
            ("an alpha that is 255 everywhere", encoded(CUT.convert("RGB").convert("RGBA")), "no transparent pixel"),
            ("a black grey PNG with an alpha of 255", encoded(Image.new("LA", (9, 9), (0, 255))), "no transparent pixel"),
            ("an alpha that is never quite 0", encoded(Image.new("RGBA", (9, 9), (1, 1, 1, 1))), "no transparent pixel"),
            ("a 16-bit PNG", png(2, 1, 6, [bytes(17)], depth=16), "16-bit"),
            ("an interlaced PNG", png(1, 1, 6, [bytes(5)], interlace=1), "interlaced"),
            ("a WebP with alpha", encoded(CUT, "WEBP", lossless=True), "a WebP"),
            ("a JPEG", encoded(CUT.convert("RGB"), "JPEG"), "a JPEG"),
            ("no picture at all", b"hello", "not a picture"),
            ("a PNG cut short", encoded(noisy)[:200], "damaged"),
            ("a PNG with rows missing", png(5, 9, 6, [bytes([0]) + b"\xff" * 20]), "ends early"),
            ("a PNG with no header", b"\x89PNG\r\n\x1a\n", "damaged"),
            ("a PNG with an unknown filter", png(1, 1, 6, [b"\x09\0\0\0\xff"]), "unknown row filter")):
        why = refusal(data)
        check(f"{what} is refused by name", why is not None and needle in why, why)


class Server:
    """Gives `pictures` from its input folder and records each prompt, which it then refuses to validate."""

    def __init__(self, pictures):
        self.pictures, self.prompts, self.asked = pictures, [], []

    def __enter__(self):
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
                me.asked.append(q)
                data = me.pictures.get("/".join(p for p in (q.get("subfolder"), q.get("filename")) if p))
                self._send(200, data) if data is not None and q.get("type") == "input" else self._send(404, b"")

            def do_POST(self):
                me.prompts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["prompt"])
                self._send(400, b'{"error": "stand-in"}')
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.http.shutdown()
        self.http.server_close()


def run(script, argv, server):
    """Run a script as its command line would, with its built-in address led to `server`; (exit status, output)."""
    real, kept, out, code = urllib.request.urlopen, sys.argv, io.StringIO(), 0

    def led(req, *a, **kw):
        if isinstance(req, str):
            return real(req.replace(OWN_BASE, server.url), *a, **kw)
        req.full_url = req.full_url.replace(OWN_BASE, server.url)
        return real(req, *a, **kw)
    urllib.request.urlopen, sys.argv = led, [script, *map(str, argv)]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            runpy.run_path(str(HERE / script), run_name="__main__")
    except SystemExit as e:
        code = e.code
    except Exception as e:  # noqa: BLE001 - a crash is a result here, not the suite's end
        code = f"{type(e).__name__}: {e}"
    finally:
        urllib.request.urlopen, sys.argv = real, kept
    return code, out.getvalue()


SCRIPTS = {"run_trellis2.py": lambda name: [name], "run_trellis2_full.py": lambda name: [name],
           "run_trellis2_decode.py": lambda name: [name, 512, "3d/x"],
           "trellis2_latent_io.py": lambda name: ["save", name, 1024, "3d/x"]}


def test_scripts(tmp):
    pictures = {"cut.png": encoded(CUT), "sub/nested.png": encoded(CUT), "rgb.png": encoded(CUT.convert("RGB")),
                "solid.png": encoded(CUT.convert("RGB").convert("RGBA")), "webp.png": encoded(CUT, "WEBP", lossless=True),
                "palette.png": encoded(CUT.convert("RGB").convert("P"))}

    def saved(name, extra=None):
        g = {"122": {"class_type": "LoadImage", "inputs": {"image": name}}, "192": IC.mask_node("122"),
             "312": {"class_type": "ImageCropToMask", "inputs": {"images": ["122", 0], "masks": ["192", 0]}}, **(extra or {})}
        path = tmp / "graph.json"
        path.write_text(json.dumps(g))
        return [path]

    for script, argv in {**SCRIPTS, "run_api_graph.py": saved}.items():
        with Server(pictures) as s:
            code, out = run(script, argv("cut.png"), s)
            g = s.prompts[0] if s.prompts else {}
            kinds = [n["class_type"] for n in g.values()]
            check(f"{script}: a cut-out is queued, with its subject from its own alpha and no background removal",
                  len(s.prompts) == 1 and not {"LoadBackgroundRemovalModel", "RemoveBackground"} & set(kinds)
                  and g["312"]["inputs"]["masks"] == ["192", 0]
                  and g["192"] == {"class_type": "InvertMask", "inputs": {"mask": ["122", 1]}}, (code, out[-300:]))
            check(f"{script}: an input in a folder is found", run(script, argv("sub/nested.png"), s)[0] == 2 and len(s.prompts) == 2, s.asked)
        with Server(pictures) as s:
            for name, needle in (("rgb.png", "RGB PNG"), ("solid.png", "no transparent pixel"), ("palette.png", "palette PNG"),
                                 ("webp.png", "a WebP"), ("absent.png", "404")):
                code, out = run(script, argv(name), s)
                check(f"{script}: {name} is refused by name, with the way to make a cut-out, before the prompt is posted",
                      code == 2 and "REFUSED" in out and f"'{name}'" in out and needle in out
                      and (name == "absent.png" or "cliptools.py still" in out) and not s.prompts, (code, out[-300:]))
    with Server(pictures) as s:
        for kind in ("LoadBackgroundRemovalModel", "RemoveBackground"):
            code, out = run("run_api_graph.py", saved("cut.png", {"193": {"class_type": kind, "inputs": {}}}), s)
            check(f"run_api_graph.py: a saved graph that holds {kind} is refused, naming the node",
                  code == 2 and f"node 193 is {kind}" in out and not s.prompts, (code, out[-300:]))
        path = tmp / "plain.json"
        path.write_text(json.dumps({"1": {"class_type": "LoadImage", "inputs": {"image": "rgb.png"}},
                                    "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}}}))
        run("run_api_graph.py", [path], s)
        check("run_api_graph.py: a picture whose alpha nothing reads is not checked", len(s.prompts) == 1)


def main():
    print("input_cutout")
    test_refusal()
    with tempfile.TemporaryDirectory() as t:
        test_scripts(Path(t))
    print(f"{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all ok'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
