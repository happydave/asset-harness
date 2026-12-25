"""A local stand-in for ComfyUI's HTTP API, for tests: it records each graph and paints what the prompt asks for.

A picture is a grey subject on the ground colour the prompt names (white when it names none), saved under the graph's own
SaveImage prefixes. Loopback only; stdlib + PIL.
"""
import io
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image, ImageDraw

GROUNDS = {"magenta background": (200, 105, 190), "green chroma key background": (75, 190, 105),
           "blue chroma key background": (70, 100, 205)}


def paint(prompt, ports=False, size=256):
    ground = next((c for words, c in GROUNDS.items() if words in prompt), (255, 255, 255))
    big = Image.new("RGB", (size * 4, size * 4), ground)
    d = ImageDraw.Draw(big)
    c, r = size * 2, int(size * 1.2)
    d.ellipse((c - r, c - r, c + r, c + r), fill=(120, 118, 122))
    if ports:
        w = int(size * 4 * 0.09)
        d.rectangle((c - w, 0, c + w, size * 4), fill=(120, 118, 122))
        d.rectangle((0, c - w, size * 4, c + w), fill=(120, 118, 122))
    return big.resize((size, size), Image.BOX)


class FakeComfy:
    """`with FakeComfy() as f:` serves at `f.url`; `f.graphs` holds what was queued and `f.requests` every path asked."""

    def __init__(self, painter=paint):
        self.painter, self.graphs, self.requests, self.files = painter, [], [], {}

    def __enter__(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, body, kind="application/json", code=200):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                fake.requests.append(self.path)
                if self.path == "/upload/image":
                    return self._send({"name": "control.png"})
                fake.graphs.append(json.loads(body)["prompt"])
                self._send({"prompt_id": str(len(fake.graphs) - 1), "node_errors": {}})

            def do_GET(self):
                fake.requests.append(self.path)
                u = urllib.parse.urlparse(self.path)
                if u.path.startswith("/history/"):
                    pid = u.path.rsplit("/", 1)[1]
                    return self._send({pid: {"status": {"status_str": "success", "completed": True},
                                             "outputs": fake._outputs(int(pid))}})
                name = urllib.parse.parse_qs(u.query).get("filename", [""])[0]
                if u.path == "/view" and name in fake.files:
                    return self._send(fake.files[name], "image/png")
                self._send({}, code=404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()

    def _outputs(self, pid):
        graph, out = self.graphs[pid], {}
        prompt = " ".join(n["inputs"]["text"] for n in graph.values() if n["class_type"] == "CLIPTextEncode")
        for node_id, n in graph.items():
            if n["class_type"] == "SaveImage":
                name = n["inputs"]["filename_prefix"].rsplit("/", 1)[-1] + f"_{pid:05d}_.png"
                buf = io.BytesIO()
                self.painter(prompt).save(buf, "PNG")
                self.files[name] = buf.getvalue()
                out[node_id] = {"images": [{"filename": name, "subfolder": "", "type": "output"}]}
        return out
