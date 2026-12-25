#!/usr/bin/env python3
"""Tests for generate_concepts.py against a stand-in ComfyUI on loopback. Plain `python3 test_generate_concepts.py`.

The cut-out needs the cliptools venv (2d/cliptools/README.md). Needs Pillow.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import generate_concepts as G  # noqa: E402
from fake_comfy import FakeComfy, paint  # noqa: E402 - on the path generate_concepts adds
from PIL import Image  # noqa: E402

FAILS = []
PHRASES = G.key_ground.PHRASES


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


def run(*argv):
    out, kept, code = io.StringIO(), sys.argv, None
    sys.argv = ["generate_concepts.py", *map(str, argv)]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = G.main()
    except SystemExit as e:
        code = str(e.code)
    except Exception as e:  # noqa: BLE001 - a crash is a result here, not the suite's end
        code = f"{type(e).__name__}: {e}"
    finally:
        sys.argv = kept
    return code, out.getvalue()


def prompts(fake):
    return [g["5"]["inputs"]["text"] for g in fake.graphs]


def main():
    print("generate_concepts")
    with tempfile.TemporaryDirectory() as t, FakeComfy() as f:
        out = Path(t) / "o"
        code, said = run("--server", f.url, "--out", out, "--seeds", "11", "--shapes", "barrel", "chair", "stump",
                         "--key", "chair=magenta", "stump=blue")
        want = ["green", "magenta", "blue"]
        check("each prompt asks for its own key's ground and not the grey one, and --key reaches only the shapes it names",
              code == 0 and [[k for k in PHRASES if PHRASES[k] in p] for p in prompts(f)] == [[k] for k in want]
              and not any("grey background" in p or "{ground}" in p for p in prompts(f)), (code, said[-300:], prompts(f)))
        check("the ground is swapped inside the frame, which is otherwise as it was",
              prompts(f)[0] == f"{G.SHAPES['barrel']} {G.FRAME}".replace("plain light grey background", PHRASES["green"]))
        for shape, key in zip(("barrel", "chair", "stump"), want):
            cut, rec = out / f"{shape}_s11_cutout.png", json.loads((out / f"{shape}_s11.recipe.json").read_text())
            with Image.open(cut) as im:
                a = im.getchannel("A").histogram()
            check(f"{shape}: the cut-out and its report land beside the opaque picture, and the recipe names both and the key",
                  a[0] and a[255] and (out / f"{shape}_s11.png").is_file()
                  and json.loads((out / f"{shape}_s11_cutout.cutout.json").read_text())["key"] == key
                  and json.loads((out / f"{shape}_s11_cutout.cutout.json").read_text())["strip_lean"] is True
                  and rec["key"] == key and rec["cutout"] == str(cut) and rec["outputs"] == [str(out / f"{shape}_s11.png")], rec["key"])

    manifest = json.loads((HERE / "zone_pool_manifest.json").read_text())
    with tempfile.TemporaryDirectory() as t, FakeComfy() as f:
        out = Path(t) / "o"
        code, said = run("--server", f.url, "--out", out, "--seeds", "1", "--manifest", HERE / "zone_pool_manifest.json",
                         "--only", "barrel", "bottle", "--key", "bottle=magenta")
        check("the committed manifest works as it is, with a key named for its green bottle", code == 0
              and PHRASES["green"] in prompts(f)[0] and PHRASES["magenta"] in prompts(f)[1]
              and json.loads((out / "bottle_s1.recipe.json").read_text())["provisional"] == manifest["provisional"], (code, said[-300:]))
        own = {**manifest, "items": [{**i, "key": "blue"} if i["name"] == "jar" else i for i in manifest["items"]]}
        path = Path(t) / "own.json"
        path.write_text(json.dumps(own))
        f.graphs.clear()
        run("--server", f.url, "--out", out, "--seeds", "1", "--manifest", path, "--only", "jar")
        run("--server", f.url, "--out", out, "--seeds", "1", "--manifest", path, "--only", "jar", "--key", "jar=magenta")
        check("an item's own key is used, and --key overrides it", PHRASES["blue"] in prompts(f)[0]
              and PHRASES["magenta"] in prompts(f)[1], prompts(f))

        f.requests.clear()
        path.write_text(json.dumps({**manifest, "frame": "on a white table"}))
        for what, argv, needle in (
                ("a frame without the plain ground", ("--manifest", path, "--only", "jar"), "plain light grey background"),
                ("a --key for a shape that is not in the run", ("--shapes", "chair", "--key", "barrel=blue"), "--key barrel=blue"),
                ("a --key of no known colour", ("--shapes", "chair", "--key", "chair=red"), "--key chair=red")):
            code, said = run("--server", f.url, "--out", Path(t) / "none", *argv)
            check(f"{what} is refused before any request", needle in str(code) and not f.requests
                  and not (Path(t) / "none").exists(), (code, f.requests))
        kept = os.environ.get("CLIPTOOLS_PYTHON")
        os.environ["CLIPTOOLS_PYTHON"] = str(Path(t) / "nowhere")
        try:
            code, said = run("--server", f.url, "--out", Path(t) / "none", "--shapes", "chair")
        finally:
            os.environ.pop("CLIPTOOLS_PYTHON")
            if kept is not None:
                os.environ["CLIPTOOLS_PYTHON"] = kept
        check("without the keyer it stops before any request, naming the setup", "pip install -r" in str(code)
              and not f.requests, (code, f.requests))

    with tempfile.TemporaryDirectory() as t, \
            FakeComfy(lambda p: Image.new("RGB", (256, 256), "white") if "barrel" in p else paint(p)) as f:
        out = Path(t)
        code, said = run("--server", f.url, "--out", out, "--seeds", "1", "--shapes", "barrel", "chair")
        rec = json.loads((out / "barrel_s1.recipe.json").read_text())
        check("a picture off its key keeps its opaque file and has no cut-out in its recipe; the next is made; the status is 1",
              code == 1 and "NOT CUT OUT" in said and rec["cutout"] is None and (out / "barrel_s1.png").is_file()
              and not (out / "barrel_s1_cutout.png").exists() and (out / "chair_s1_cutout.png").is_file(), (code, said[-300:]))
    print(f"{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all ok'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
