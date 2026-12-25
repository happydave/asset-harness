#!/usr/bin/env python3
"""Tests that every 2d generator asks for a key-colour ground and cuts it out locally — plain python3, no pytest.

Run:  python3 test_key_ground.py
Each driver runs end to end against a stand-in server on loopback (fake_comfy.py); no GPU and no other host. The cut-out
needs the cliptools venv (../cliptools/README.md). Exits 0 when every check passes, 1 otherwise.
"""
import contextlib
import importlib
import importlib.util
import io
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from PIL import Image  # noqa: E402
import generate_emoji  # noqa: E402
import key_ground  # noqa: E402
import run_zimage_controlnet as base  # noqa: E402
from fake_comfy import FakeComfy, paint  # noqa: E402

_results = []
DRIVERS = {  # driver: (its arguments, how many sprites, the keys of its subjects in order)
    "generate_celestial": ([], 6, ["green"] * 6),
    "generate_fleet": ([], 2, ["green"] * 2),
    "generate_leg_segment": (["--count", "2"], 2, ["green"] * 2),
    "generate_modules": ([], 5, ["green"] * 5),
    "generate_planets": ([], 8, ["green", "green", "magenta", "green", "magenta", "green", "green", "green"]),
    "generate_spider_miner": (["--count", "2"], 2, ["green"] * 2),
}


def check(name, cond, detail=""):
    _results.append(bool(cond))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}{' - ' + str(detail) if detail else ''}")


def run(mod, argv, server, home):
    """Run a driver's main in-process with its folder moved to `home`; returns (exit code, output)."""
    out, code = io.StringIO(), 0
    old = sys.argv, mod.__file__, getattr(mod, "SERVER", None)
    sys.argv, mod.__file__ = [mod.__name__, *map(str, argv)], str(home / "driver.py")
    if old[2] is not None:
        mod.SERVER = server
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            mod.main()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
        out.write(str(e.code))
    except Exception as e:  # noqa: BLE001 - a crash is a result here, not the suite's end
        code = f"{type(e).__name__}: {e}"
    finally:
        sys.argv, mod.__file__ = old[0], old[1]
        if old[2] is not None:
            mod.SERVER = old[2]
    return code, out.getvalue()


def prompt_of(graph):
    return graph["2"]["inputs"]["text"]


def unclean(graph, key):
    """Why a graph is not a key-colour graph, or None."""
    text, p = json.dumps(graph).lower(), prompt_of(graph)
    for word in ("birefnet", "removebackground", "bg_removal", "backgroundremoval"):
        if word in text:
            return f"names {word}"
    if key_ground.PHRASES[key] not in p:
        return f"does not ask for {key}: {p[:80]}"
    for word in ("white background", "white space", key_ground.GROUND):
        if word in p:
            return f"still says {word}"
    return None


def soft(path):
    if not path.is_file():
        return False
    with Image.open(path) as im:
        if im.mode != "RGBA":
            return False
        h = im.getchannel("A").histogram()
        return h[0] > 0 and h[255] > 0 and sum(h[9:247]) > 50


def test_graphs():
    for model in base.MODELS:
        why = unclean(base.build_graph("c.png", base.compose("a ship"), 1, 0.85, model=model), "green")
        check(f"graph: run_zimage_controlnet {model} loads no background model and asks for the key", why is None, why)
    for model in generate_emoji.MODELS:
        prompt = generate_emoji.compose("a hat", key="magenta")
        why = unclean(generate_emoji.build_graph(prompt, "n", 1, 512, "p", model=model), "magenta")
        check(f"graph: generate_emoji {model} loads no background model and asks for the key", why is None, why)
    check("ground: a style that names no place for it gets it at the end",
          key_ground.fill("a style", "blue") == f"a style, {key_ground.PHRASES['blue']}")


def test_drivers(tmp):
    for name, (argv, count, keys) in DRIVERS.items():
        mod = importlib.import_module(name)
        home = tmp / name
        home.mkdir()
        ports = name == "generate_modules"
        with FakeComfy(lambda p, ports=ports: paint(p, ports)) as f:
            extra = ["--server", f.url, "--out", home / "out"] if argv else []
            code, out = run(mod, [*argv, *extra], f.url, home)
        why = [unclean(g, k) for g, k in zip(f.graphs, keys)]
        ok = code == 0 and len(f.graphs) == count and not any(why)
        check(f"{name}: each graph is clean and on its subject's key", ok,
              count if ok else (code, len(f.graphs), why, out[-300:]))
        sprites = sorted(home.rglob("*_rgba_*.png"))
        check(f"{name}: a soft-edged sprite and its report lie beside each opaque render", len(sprites) == count and all(
            soft(p) and p.with_name(p.name.replace("_rgba_", "_opaque_")).is_file()
            and p.with_name(p.stem + ".cutout.json").is_file() for p in sprites), len(sprites))
        named = [e["rgba"] for m in home.rglob("*manifest.json") for v in json.loads(m.read_text()).values()
                 if isinstance(v, list) for e in v]
        check(f"{name}: its manifest names every sprite", sorted(named, key=str) == [p.name for p in sprites], named)
        records = [json.loads(m.read_text()) for m in home.rglob("*manifest.json")]
        recorded = {e.get("prompt") or f"{r['style']}, {r['subject']}" for r in records for v in r.values()
                    if isinstance(v, list) for e in v}
        check(f"{name}: its manifest holds each prompt as it was sent", recorded == {prompt_of(g) for g in f.graphs}, recorded)


def test_batch(tmp):
    planets = importlib.import_module("generate_planets")
    home = tmp / "refused"
    home.mkdir()
    with FakeComfy(lambda p: Image.new("RGB", (256, 256), "white") if "crimson" in p else paint(p)) as f:
        code, out = run(planets, [], f.url, home)
    ships = [e for m in home.rglob("*manifest.json") for e in json.loads(m.read_text())["ships"]]
    check("a refused sprite is null in the manifest, and the ones after it are still made", code == 0 and "NOT CUT OUT" in out
          and [e["rgba"] is None for e in ships] == [False] * 6 + [True, False], (code, [e["rgba"] for e in ships]))
    for name, table in (("generate_celestial", "ASTEROIDS"), ("generate_fleet", "FLEET"), ("generate_modules", "MODULES")):
        mod = importlib.import_module(name)
        spec = getattr(mod, table)[1]
        home = tmp / f"{name}-key"
        home.mkdir()
        spec["key"] = "blue"
        try:
            with FakeComfy(lambda p, ports=name == "generate_modules": paint(p, ports)) as f:
                code, out = run(mod, [], f.url, home)
        finally:
            del spec["key"]
        blue = [key_ground.PHRASES["blue"] in prompt_of(g) for g in f.graphs]
        check(f"{name}: a subject's own key is its ground and its cut", code == 0 and sum(blue) == 1
              and "NOT CUT OUT" not in out and spec["subject"] in prompt_of(f.graphs[blue.index(True)]), out[-200:])


def test_single(tmp):
    control = tmp / "c.png"
    Image.new("RGB", (8, 8)).save(control)
    with FakeComfy() as f:
        code, out = run(base, ["--server", f.url, "--control", control, "--out", tmp / "one", "--key", "magenta"], None, tmp)
        rec = json.loads((tmp / "one" / "last_run.json").read_text())
        check("run_zimage_controlnet: --key picks the ground, and the record names it", code == 0
              and unclean(f.graphs[0], "magenta") is None and rec["key"] == "magenta" and "bg" not in rec["models"], out[-200:])
        check("run_zimage_controlnet: the sprite is cut", len(list((tmp / "one").glob("*_rgba_*.png"))) == 1)
        code, out = run(base, ["--server", f.url, "--control", control, "--out", tmp / "two", "--prompt", "a ship on white"], None, tmp)
        check("run_zimage_controlnet: a picture on white fails the run, keeping the opaque render", code == 1
              and "NOT CUT OUT" in out and "not green" in out and len(list((tmp / "two").glob("*_opaque_*.png"))) == 1
              and not list((tmp / "two").glob("*_rgba_*")), out[-200:])
    with FakeComfy(lambda p: paint(p, True)) as f:
        def go(folder, *more):
            return run(base, ["--server", f.url, "--control", control, "--out", tmp / folder, *more], None, tmp)[0]
        check("run_zimage_controlnet: --min-ring lets a subject reach the frame", go("three") == 1
              and go("four", "--min-ring", "0.6") == 0)


def test_emoji(tmp):
    with FakeComfy() as f:
        code, out = run(generate_emoji, ["--server", f.url, "--out", tmp / "e", "--seeds", "1"], None, tmp)
        got = {n: json.loads((tmp / "e" / f"{n}_s1.recipe.json").read_text()) for n in generate_emoji.DIRECTIONS}
        want = {n: "magenta" if n in ("circuit-bloom", "glowing-object") else "green" for n in got}
        why = [unclean(r["graph"], want[n]) for n, r in got.items()]
        check("emoji: each direction is on its own key, and its recipe names it", code == 0 and not any(why)
              and {n: r["key"] for n, r in got.items()} == want
              and all("bg" not in r["models"] for r in got.values()), (code, why))
        check("emoji: the cut-out keeps the name <stem>.png, beside <stem>_opaque.png and its report",
              all(soft(tmp / "e" / f"{n}_s1.png") and (tmp / "e" / f"{n}_s1_opaque.png").is_file()
                  and (tmp / "e" / f"{n}_s1.cutout.json").is_file() for n in got))
        code, out = run(generate_emoji, ["--server", f.url, "--out", tmp / "r", "--replay",
                                         tmp / "e" / "circuit-bloom_s1.recipe.json"], None, tmp)
        check("emoji: --replay runs a new recipe on its own key",
              code == 0 and soft(tmp / "r" / "circuit-bloom_s1_replay.png"), out[-200:])
        run(generate_emoji, ["--server", f.url, "--out", tmp / "k", "--seeds", "1", "--subject", "a frog",
                             "--name", "frog", "--key", "blue"], None, tmp)
        check("emoji: --key sets a one-off subject's ground", unclean(f.graphs[-1], "blue") is None, unclean(f.graphs[-1], "blue"))
    olds = sorted((HERE.parent / "findings").glob("samples-2026-09-01-world-of-magic/emoji/*.recipe.json"))
    with FakeComfy() as f:
        done = [run(generate_emoji, ["--server", f.url, "--out", tmp / "old", "--replay", p], None, tmp) for p in olds]
        check("emoji: --replay refuses each committed BiRefNet recipe by its loader and asks the server nothing",
              len(olds) == 6 and all(c == 1 and "LoadBackgroundRemovalModel" in o for c, o in done) and not f.requests,
              (len(olds), f.requests))
    (tmp / "w").mkdir()
    for old in ("hat-and-wand_s1.png", "hat-and-wand_s1.cutout.json", "hat-and-wand_s2.png"):
        (tmp / "w" / old).write_text("an earlier run's")
    with FakeComfy(lambda p: Image.new("RGB", (256, 256), "white")) as f:
        code, out = run(generate_emoji, ["--server", f.url, "--out", tmp / "w", "--seeds", "1",
                                         "--directions", "hat-and-wand"], None, tmp)
        check("emoji: a refused candidate leaves no earlier cut-out or report beside its picture, and other files stay",
              sorted(p.name for p in (tmp / "w").iterdir()) == ["hat-and-wand_s1.recipe.json", "hat-and-wand_s1_opaque.png",
                                                                "hat-and-wand_s2.png"],
              sorted(p.name for p in (tmp / "w").iterdir()))
        check("a refused cut never names the picture itself as out of date",
              key_ground.stale("a/x.png", "a/x.png") == [Path("a/x.cutout.json")]
              and key_ground.stale("a/x_opaque.png", "a/x.png") == [Path("a/x.png"), Path("a/x.cutout.json")])
        check("emoji: a refused candidate is reported, not counted and sets the status, and its opaque render is kept", code == 1
              and "NOT CUT OUT" in out and "0 of 1 cut out" in out and (tmp / "w" / "hat-and-wand_s1_opaque.png").is_file()
              and not (tmp / "w" / "hat-and-wand_s1.png").exists(), out[-200:])


def test_missing_keyer(tmp):
    old = os.environ.get("CLIPTOOLS_PYTHON")
    try:
        for what, py in (("absent", str(tmp / "nowhere" / "python")), ("without NumPy", sys.executable)):
            if what != "absent" and importlib.util.find_spec("numpy") and importlib.util.find_spec("scipy"):
                print(f"[SKIP] no keyer ({what}): this interpreter has NumPy and SciPy")
                continue
            os.environ["CLIPTOOLS_PYTHON"] = py
            for name in ("run_zimage_controlnet", "generate_emoji", *DRIVERS):
                with FakeComfy() as f:
                    extra = [] if name in DRIVERS and not DRIVERS[name][0] else ["--server", f.url, "--out", tmp / "x"]
                    code, out = run(importlib.import_module(name), extra, f.url, tmp)
                check(f"no keyer ({what}): {name} stops before the first request, naming the setup", code == 1
                      and "pip install -r" in out and not f.requests, (code, f.requests, out[-160:]))
    finally:
        os.environ.pop("CLIPTOOLS_PYTHON", None)
        if old is not None:
            os.environ["CLIPTOOLS_PYTHON"] = old


def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        test_graphs()
        test_drivers(tmp)
        test_batch(tmp)
        test_single(tmp)
        test_emoji(tmp)
        test_missing_keyer(tmp)
    failed = _results.count(False)
    print(f"\n{len(_results) - failed}/{len(_results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
