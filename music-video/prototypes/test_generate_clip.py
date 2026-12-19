#!/usr/bin/env python3
"""Regression checks for generate_clip.py's graph and CLI. Plain `python3 test_generate_clip.py`, no pytest.

Every side effect is faked: uploads and jobs are recorders, so nothing reaches a server. Covers --high-steps,
--last-image, their refusals, graphs without them against the fixture test_generate_clip_base.json (made from the
script before the flags existed), and WI 2839's pinned and unpinned walk graphs from
../../rigged-avatars/wan_action/findings/runs/.
"""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import generate_clip as gc  # noqa: E402
import generate_clip_single as single  # noqa: E402

RUNS = HERE.parents[1] / "rigged-avatars/wan_action/findings/runs"
FAILURES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


class Captured(Exception):
    pass


def run_cli(argv: list[str], image: Path, gc=gc) -> dict:
    """Run the script's main() with recorders for upload_image and run_job; return uploads, graph, exit code and stdout."""
    rec: dict = {"uploads": [], "graph": None, "exit": None}

    def upload(server, path):
        rec["uploads"].append(Path(path))
        return Path(path).name

    def run_job(server, graph, out, **kw):
        rec["graph"] = graph
        raise Captured

    saved = gc.upload_image, gc.comfy_client.run_job
    gc.upload_image, gc.comfy_client.run_job = upload, run_job
    sys.argv = ["generate_clip.py", "--server", "http://127.0.0.1:9", "--image", str(image), "--prompt", "P", *argv]
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            gc.main()
    except Captured:
        rec["exit"] = 0
    except SystemExit as e:
        rec["exit"] = e.code
    finally:
        gc.upload_image, gc.comfy_client.run_job = saved
    rec["stdout"], rec["stderr"] = out.getvalue(), err.getvalue()
    return rec


def split(g: dict) -> tuple:
    return (g["40"]["inputs"]["end_at_step"], g["41"]["inputs"]["start_at_step"], g["41"]["inputs"]["end_at_step"])


def test_high_steps() -> None:
    g = gc.build_graph("s.png", "P", width=480, height=832, frames=81, fps=16, seed=1, use_lora=False, steps=20,
                       cfg=3.5, prefix="t", high_steps=8)
    check("high_steps 8 of 20 splits 8/12", split(g) == (8, 8, 20), str(split(g)))
    g = gc.build_graph("s.png", "P", width=1280, height=720, frames=33, fps=16, seed=1, use_lora=True, steps=4,
                       cfg=1.0, prefix="t", high_steps=3)
    check("high_steps 3 of 4 splits 3/1", split(g) == (3, 3, 4), str(split(g)))


def test_end_image() -> None:
    kw = dict(width=480, height=832, frames=81, fps=16, seed=1, use_lora=False, steps=20, cfg=3.5, prefix="t")
    g = gc.build_graph("s.png", "P", end_image="s.png", **kw)
    n = g["30"]
    check("same end image: FLF node", n["class_type"] == "WanFirstLastFrameToVideo", n["class_type"])
    check("same end image: end_image is node 5", n["inputs"].get("end_image") == ["5", 0], str(n["inputs"]))
    check("same end image: no second LoadImage",
          [k for k, v in g.items() if v["class_type"] == "LoadImage"] == ["5"])
    g = gc.build_graph("s.png", "P", end_image="e.png", **kw)
    loads = {k: v["inputs"]["image"] for k, v in g.items() if v["class_type"] == "LoadImage"}
    end = g["30"]["inputs"].get("end_image")
    check("other end image: its own LoadImage", sorted(loads.values()) == ["e.png", "s.png"], str(loads))
    check("other end image: end_image points at it", end is not None and loads.get(end[0]) == "e.png", str(end))
    g = gc.build_graph("s.png", "P", **kw)
    check("no end image: WanImageToVideo, no end_image",
          g["30"]["class_type"] == "WanImageToVideo" and "end_image" not in g["30"]["inputs"])


def test_recorded_wi2839() -> None:
    """Rebuild WI 2839's B3walk_s1 (pinned) and B2walk_s1 (unpinned) and compare node by node."""
    for tag, pinned in (("B3walk_s1", True), ("B2walk_s1", False)):
        rec = json.loads((RUNS / f"{tag}.run.json").read_text())["graph"]
        image = rec["5"]["inputs"]["image"]
        g = gc.build_graph(image, rec["3"]["inputs"]["text"], width=480, height=832, frames=81, fps=16, seed=1,
                           use_lora=False, steps=20, cfg=3.5, prefix="t", high_steps=8,
                           end_image=image if pinned else None)
        for k in ("1", "2", "3", "10", "12", "20", "22", "30", "40", "41", "50"):
            check(f"{tag} node {k} equals the recorded graph", g.get(k) == rec.get(k))
        # Node 4 differs only in text: WI 2839 appended its own terms to the stock negative.
        g4 = {**g["4"], "inputs": {**g["4"]["inputs"], "text": None}}
        r4 = {**rec["4"], "inputs": {**rec["4"]["inputs"], "text": None}}
        check(f"{tag} node 4 equals the recorded graph but for its text", g4 == r4)
        check(f"{tag} recorded negative starts with the stock one", rec["4"]["inputs"]["text"].startswith(gc.NEGATIVE))
        g5 = {**g["5"], "inputs": {k: v for k, v in g["5"]["inputs"].items() if k != "upload"}}
        check(f"{tag} node 5 equals the recorded graph but for upload", g5 == rec["5"])


def test_unchanged_without_flags(tmp: Path) -> None:
    base = json.loads((HERE / "test_generate_clip_base.json").read_text())
    still = tmp / "still.png"
    for name, argv in base["cli"].items():
        rec = run_cli(argv, still)
        check(f"{name}: graph equals the base revision's", rec["graph"] == base["graphs"][name])
    for name, kw in base["calls"].items():
        check(f"{name}: graph equals the base revision's",
              gc.build_graph("still.png", "P", **kw) == base["graphs"][name])


def test_refusals(tmp: Path) -> None:
    still = tmp / "still.png"
    other_dir = tmp / "b"
    other_dir.mkdir()
    (other_dir / "still.png").write_bytes(b"x")
    unreadable = tmp / "unreadable.png"
    unreadable.write_bytes(b"x")
    unreadable.chmod(0)
    cases = {
        "--high-steps 0": ["--no-lora", "--high-steps", "0"],
        "--high-steps 20 of 20": ["--no-lora", "--high-steps", "20"],
        "--high-steps 4 of 4": ["--high-steps", "4"],
        "--high-steps 6 of --steps 6": ["--no-lora", "--steps", "6", "--high-steps", "6"],
        "--last-image missing": ["--no-lora", "--last-image", str(tmp / "nope.png")],
        "--last-image unreadable": ["--no-lora", "--last-image", str(unreadable)],
        "--last-image same base name": ["--no-lora", "--last-image", str(other_dir / "still.png")],
    }
    for name, argv in cases.items():
        rec = run_cli(argv, still)
        check(f"refuses {name}: exit 2", rec["exit"] == 2, f"exit {rec['exit']}")
        check(f"refuses {name}: nothing uploaded", rec["uploads"] == [], str(rec["uploads"]))
        flag = argv[-2]
        check(f"refuses {name}: names {flag}", flag in rec["stderr"], rec["stderr"][-120:])
    rec = run_cli(["--no-lora", "--high-steps", "19"], still)
    check("--high-steps 19 of 20 builds and uploads", rec["exit"] == 0 and rec["uploads"] == [still],
          f"exit {rec['exit']} uploads {rec['uploads']}")
    rec = run_cli(["--high-steps", "5", "--steps", "6"], still)
    check("--high-steps bound follows --steps", rec["exit"] == 0 and split(rec["graph"]) == (5, 5, 6))


def test_samplers(tmp: Path) -> None:
    for script in (gc, single):
        for sampler in ("uni_pc", "uni_pc_bh2", "sa_solver", "sa_solver_pece"):
            rec = run_cli(["--sampler", sampler], tmp / "still.png", script)
            check(f"{script.__name__} refuses {sampler} before any upload",
                  rec["exit"] == 2 and not rec["uploads"] and rec["graph"] is None and f"--sampler {sampler}" in rec["stderr"]
                  and "or add --other-card" in rec["stderr"], str(rec))
        for argv, sampler in (([], "euler"), (["--sampler", "dpmpp_2m"], "dpmpp_2m"),
                              (["--sampler", "uni_pc", "--other-card"], "uni_pc")):
            rec = run_cli(argv, tmp / "still.png", script)
            used = {n["inputs"]["sampler_name"] for n in (rec["graph"] or {}).values() if "sampler_name" in n["inputs"]}
            check(f"{script.__name__} runs {sampler}", rec["exit"] == 0 and used == {sampler}, str(rec))


def test_cli_wiring(tmp: Path) -> None:
    still = tmp / "still.png"
    rec = run_cli(["--no-lora", "--frames", "81", "--high-steps", "8", "--last-image", str(still)], still)
    check("CLI same file: one upload", rec["exit"] == 0 and rec["uploads"] == [still],
          f"exit {rec['exit']} uploads {rec['uploads']}")
    g = rec["graph"]
    if g is None:
        check("CLI pinned walk: built a graph", False, rec["stderr"][-120:])
        return
    check("CLI pinned walk: FLF with end on node 5",
          g["30"]["class_type"] == "WanFirstLastFrameToVideo" and g["30"]["inputs"]["end_image"] == ["5", 0])
    check("CLI pinned walk: 8/12 split", split(g) == (8, 8, 20), str(split(g)))
    check("regime line: high=8 last=pinned", "high=8 last=pinned" in rec["stdout"], rec["stdout"][:200])
    other = tmp / "end.png"
    other.write_bytes(b"x")
    rec = run_cli(["--no-lora", "--last-image", str(other)], still)
    g = rec["graph"]
    end = g["30"]["inputs"]["end_image"]
    check("CLI other file: two uploads, end node loads it",
          rec["uploads"] == [still, other] and g[end[0]]["inputs"]["image"] == "end.png", str(rec["uploads"]))
    rel = f"{tmp}/../{tmp.name}/still.png"
    rec = run_cli(["--no-lora", "--last-image", rel], still)
    check("CLI same file by another path: one upload", rec["exit"] == 0 and rec["uploads"] == [still],
          f"exit {rec['exit']} uploads {rec['uploads']}")
    rec = run_cli(["--no-lora"], still)
    check("regime line: high=10 last=free", "high=10 last=free" in rec["stdout"], rec["stdout"][:200])


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / "still.png").write_bytes(b"x")
        test_high_steps()
        test_end_image()
        test_recorded_wi2839()
        test_unchanged_without_flags(tmp)
        test_refusals(tmp)
        test_samplers(tmp)
        test_cli_wiring(tmp)
    print(f"\n{len(FAILURES)} failed" if FAILURES else "\nall passed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
