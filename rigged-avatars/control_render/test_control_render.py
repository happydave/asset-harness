#!/usr/bin/env python3
"""Checks for control_render — plain python, no pytest.

    rigged-avatars/control_render/.venv/bin/python rigged-avatars/control_render/test_control_render.py
    ... test_control_render.py --integration --pin "taskset -c 28-31"     # renders robot.glb on ai2 under a claim

Exits 0 when every check passes, 1 otherwise. Unit checks need no Blender; integration checks drive the runner.
"""
import argparse
import contextlib
import hashlib
import io
import json
import math
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

import cameras  # noqa: E402
import control_render  # noqa: E402
import funcontrol_check  # noqa: E402
import keypoints  # noqa: E402
import passes  # noqa: E402
import pngio  # noqa: E402
import timing  # noqa: E402
from safety import may_remove_remote, may_write  # noqa: E402
from vendor.comfy_sprite_lab.coco18 import COLOURS, LIMBS  # noqa: E402

ROBOT_TABLE = HERE / "tables" / "robot.json"
ROBOT_GLB = REPO / "rigged-avatars" / "prototypes" / "out" / "robot.glb"
ROBOT_BONES = {"hips", "spine", "chest", "neck", "head"} | {f"{b}.{s}" for b in (
    "shoulder", "upper_arm", "forearm", "hand", "thigh", "shin", "foot") for s in "LR"}
ROBOT_REST = {"head": (0, 0, 1.55), "neck": (0, 0, 1.45)}
_results = []


def check(name, cond, detail=None):
    _results.append(bool(cond))
    tail = "" if detail is None or (isinstance(detail, str) and not detail) else f" - {detail}"
    print(f"[{'PASS' if cond else 'FAIL'}] {name}{tail}")


def refusal(fn, *a, exc=ValueError):
    """The refusal's message, or None when fn returns or fails some other way (printed, so it can be read).
    TableError and the cameras' and timing's refusals are ValueErrors."""
    try:
        fn(*a)
    except exc as e:
        return str(e)
    except Exception as e:  # noqa: BLE001
        print(f"       (raised {type(e).__name__}: {e}, not a refusal)")
    return None


def rot_z(deg, about=(0, 0, 0)):
    """4x4: rotation by deg about +Z through `about`."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    t = np.eye(4); t[:3, 3] = about
    r = np.eye(4); r[:2, :2] = [[c, -s], [s, c]]
    ti = np.eye(4); ti[:3, 3] = -np.asarray(about, float)
    return t @ r @ ti


# --- unit ------------------------------------------------------------------------------------------------------------

def test_vendor():
    v = HERE / "vendor" / "comfy_sprite_lab"
    for name, sha in (("LICENSE", "92b0f07a4ba02a62b05d5cad2b1f18504ba1c5e486cf110971c39ada5d5e0aa3"),
                      ("NOTICE", "666e1a79d3f3d8de8725909e276ac357809021bcd29087ae584548ad99e29897")):
        check(f"vendor: {name} is comfy-sprite-lab's, unchanged", hashlib.sha256((v / name).read_bytes()).hexdigest() == sha)
    check("vendor: 17 limbs and 18 colours, as pose_start.py at d08fffd", len(LIMBS) == 17 and len(COLOURS) == 18
          and LIMBS[1] == (1, 5) and LIMBS[12] == (1, 0) and COLOURS[1] == (255, 85, 0) and COLOURS[15] == (255, 0, 255))
    src = (v / "coco18.py").read_text()
    check("vendor: coco18.py keeps the MIT copyright notice", "Copyright (c) 2026 themessie" in src and "MIT License" in src)


def test_imports():
    """Invariant: no pose estimator and no third-party drawing code. Every module imports only the standard library,
    NumPy, Pillow (checks only), Blender's own modules and this folder's; the drawing is passes.py's."""
    import ast
    local = {q.stem for q in HERE.glob("*.py")} | {"vendor"}
    allowed = set(sys.stdlib_module_names) | {"numpy", "PIL", "bpy", "bpy_extras", "mathutils"} | local
    seen, files = set(), 0
    for path in sorted(HERE.rglob("*.py")):
        if ".venv" in path.parts:
            continue
        files += 1
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                seen |= {(a.name.split(".")[0], path.name) for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                seen.add((node.module.split(".")[0], path.name))
    roots = {m for m, _ in seen}
    check("invariant: the import scan read the tool's files and found bpy and NumPy", files >= 12 and {"bpy", "numpy"} <= roots,
          (files, sorted(roots)))
    bad = sorted((m, f) for m, f in seen if m not in allowed)
    check("invariant: no import outside stdlib, NumPy, Pillow, Blender's modules and the tool", not bad, bad)


def test_table():
    t = keypoints.load_table(ROBOT_TABLE)
    keypoints.check_bones(t, ROBOT_BONES)
    check("table 1: the robot table loads with 18 points and its bones exist", len(t["names"]) == 18)
    check("table 1: anatomical right maps to .L (the robot faces +Y)", t["points"][2]["bone"] == "upper_arm.L"
          and t["points"][5]["bone"] == "upper_arm.R")
    raw = json.loads(ROBOT_TABLE.read_text())
    skull = json.loads(json.dumps(raw)); skull["points"][0]["bone"] = "skull"
    msg = refusal(keypoints.check_bones, keypoints.load_table(skull), ROBOT_BONES)
    check("table 1: a bone the rig lacks is refused, naming it", msg and "skull" in msg, msg)
    swap = json.loads(json.dumps(raw)); swap["points"][14], swap["points"][15] = swap["points"][15], swap["points"][14]
    msg = refusal(keypoints.load_table, swap)
    check("table 1: points 14 and 15 swapped are refused, naming the index", msg and "point 14" in msg, msg)
    short = json.loads(json.dumps(raw)); short["points"] = short["points"][:17]
    msg = refusal(keypoints.load_table, short)
    check("table 1: a coco18 table of 17 points is refused", msg and "18" in msg, msg)
    custom = {**raw, "format": "custom", "points": raw["points"][:3],
              "limbs": [["nose", "neck"], ["neck", "right shoulder"], ["nose", "right shoulder"]], "colours": [[1, 2, 3], [4, 5, 6]]}
    msg = refusal(keypoints.load_table, custom)
    check("table 1: a custom table with 3 limbs and 2 colours is refused", msg and "3 colours" in msg, msg)
    tail = {**custom, "limbs": [["nose", "tail"]], "colours": [[1, 2, 3]] * 3}
    msg = refusal(keypoints.load_table, tail)
    check("table 1: a limb naming an unknown point is refused, naming it", msg and "'tail'" in msg, msg)


def test_armature():
    pick = keypoints.pick_armature
    check("armature: a rig with one armature and none named uses it", pick(["robot_rig"]) == "robot_rig")
    msg = refusal(pick, ["rig_a", "rig_b"])
    check("armature: several armatures with none named are refused, naming them", msg and "rig_a" in msg and "rig_b" in msg, msg)
    check("armature: the table's `armature` picks it among several", refusal(pick, ["rig_a", "rig_b"], "rig_b") is None
          and pick(["rig_a", "rig_b"], "rig_b") == "rig_b")
    msg = refusal(pick, ["rig_a"], "robot_rig")
    check("armature: a named armature the rig lacks is refused, naming the rig's", msg and "robot_rig" in msg and "rig_a" in msg, msg)


def test_custom_draw():
    cols = [[10, 20, 30], [40, 50, 60], [70, 80, 90]]
    t = keypoints.load_table({"rig": "fixture", "format": "custom", "forward": [0, 1, 0], "up": [0, 0, 1], "right": [1, 0, 0],
                              "points": [{"name": "hips", "bone": "hips", "offset": [0, 0, 0]},
                                         {"name": "spine", "bone": "spine", "offset": [0, 0, 0]},
                                         {"name": "chest", "bone": "chest", "offset": [0, 0, 0]}],
                              "limbs": [["hips", "spine"], ["spine", "chest"]], "colours": cols})
    pts = [(20.5, 80.5), (20.5, 50.5), (20.5, 20.5)]
    img = passes.draw_skeleton(pts, [True] * 3, t["limb_index"], t["colours_rgb"], 100, 40)
    limb = lambda c: [int(v * 0.6) for v in c]
    check("table 2: a custom table's limbs are drawn in colours[i] x 0.6",
          list(img[65, 20]) == limb(cols[0]) and list(img[35, 20]) == limb(cols[1]), (img[65, 20], img[35, 20]))
    check("table 2: and its discs in colours[i]", [list(img[int(y), int(x)]) for x, y in pts] == cols)
    seen = {tuple(c) for c in img.reshape(-1, 3)} - {(0, 0, 0)}
    check("table 2: no COCO-18 colour appears", not (seen & {tuple(c) for c in COLOURS}), seen)
    msg = refusal(keypoints.load_table, {**t, "colours": cols[:2], "limbs": [["hips", "spine"], ["spine", "chest"]]})
    check("table 2: two colours for three points are refused", msg and "3 colours" in msg, msg)


def test_cameras():
    left = cameras.to_camera([0, 1, 0], [0, 0, 1], cameras.direction("left"), 30)
    down = cameras.to_camera([0, 1, 0], [0, 0, 1], cameras.direction("down"), 30)
    check("cameras 1: left's camera vector is (-0.866, 0, 0.5)", np.allclose(left, [-0.866, 0, 0.5], atol=1e-3), left)
    check("cameras 1: down's camera vector is (0, 0.866, 0.5)", np.allclose(down, [0, 0.866, 0.5], atol=1e-3), down)
    check("cameras: the eight directions run 0 to 315 by 45", list(cameras.DIRECTIONS.values()) == list(range(0, 360, 45)))
    check("cameras: ortho_scale spans the width (box 2.0, fill 0.8, 832x480 -> 4.333)",
          abs(cameras.ortho_scale(2.0, 832, 480, 0.8) - 2.5 * 832 / 480) < 1e-9)
    d = cameras.persp_distance(2.0, 50, 832, 480, 0.8)
    vfov_half = math.atan((36 * 480 / 832 / 2) / 50)
    check("cameras: the perspective distance fills the vertical field", abs(math.tan(vfov_half) * d - 1.25) < 1e-9, d)
    msg = refusal(cameras.direction, "north")
    check("cameras: an unknown direction is refused", msg and "north" in msg, msg)


def visibility(table, deform_for, theta):
    tc = cameras.to_camera(table["forward"], table["up"], theta, 30)
    out = {}
    for i in (0, 14, 15, 16, 17):
        p = table["points"][i]
        p2 = {**p, "world_facing": keypoints.posed_facing(p["facing"], deform_for(p["bone"]), np.eye(4))}
        out[i] = keypoints.face_visible(p2, tc)
    return out


def test_visibility():
    t = keypoints.load_table(ROBOT_TABLE)
    rest = lambda bone: np.eye(4)
    want = {"down": {0: 0.866, 14: 0.775, 15: 0.775, 16: 0.0, 17: 0.0},
            "up": {0: -0.866, 14: -0.775, 15: -0.775, 16: 0.0, 17: 0.0},
            "left": {0: 0.0, 14: -0.387, 15: 0.387, 16: -0.866, 17: 0.866},
            "down_left": {0: 0.612, 14: 0.274, 15: 0.821, 16: -0.612, 17: 0.612},
            "up_left": {0: -0.612, 14: -0.821, 15: -0.274, 16: -0.612, 17: 0.612}}
    shown = {"down": {0, 14, 15, 16, 17}, "up": {16, 17}, "left": {0, 15, 17}, "down_left": {0, 14, 15, 17}, "up_left": {17}}
    for d, dots in want.items():
        got = visibility(t, rest, cameras.direction(d))
        ok_dots = all(abs(got[i][1] - v) < 2e-3 for i, v in dots.items())
        check(f"visibility: {d} dot products as worked in the plan", ok_dots, {i: round(got[i][1], 3) for i in got})
        check(f"visibility: {d} shows points {sorted(shown[d])}", {i for i in got if got[i][0]} == shown[d],
              sorted(i for i in got if got[i][0]))
    turned = lambda bone: rot_z(90, ROBOT_REST["head"]) if bone == "head" else np.eye(4)
    got = visibility(t, turned, 0)
    check("visibility: head turned 90 to the left, from down: nose visible (dot 0), left eye hidden (-0.387)",
          got[0][0] and abs(got[0][1]) < 2e-3 and not got[15][0] and abs(got[15][1] + 0.387) < 2e-3, got)
    nose = keypoints.posed_point(ROBOT_REST["head"], t["points"][0]["offset"], rot_z(90, ROBOT_REST["head"]), np.eye(4))
    check("visibility: the posed nose moves to (-0.065, 0, 1.66)", np.allclose(nose, [-0.065, 0, 1.66], atol=1e-9), nose)
    neck_turn = rot_z(90, ROBOT_REST["neck"])                 # the head inherits its parent's turn
    got = visibility(t, lambda bone: neck_turn if bone == "head" else np.eye(4), 0)
    check("visibility: the same turn on the neck still hides the left eye", not got[15][0], got[15])


def test_depth_and_normals():
    z1 = np.array([[1.0, 1.5, 2.0]]); z2 = np.array([[1.5, 2.2, 3.0]])
    near, far, zmin, zmax = passes.clip_range([z1, z2])
    check("depth: the clip range of both arrays is 0.96..3.04", abs(near - 0.96) < 1e-12 and abs(far - 3.04) < 1e-12,
          (near, far))
    a, b = passes.clip_range([z1])[:2], passes.clip_range([z2])[:2]
    check("depth: each array alone gives its own range (0.98..2.02, 1.47..3.03)",
          np.allclose(a, (0.98, 2.02)) and np.allclose(b, (1.47, 3.03)), (a, b))
    fig = np.array([[True, True, False]])
    e1, e2 = passes.encode_depth(z1, fig, near, far), passes.encode_depth(z2, np.array([[True, True, True]]), near, far)
    check("depth: 1.5 m encodes to 48521 in both arrays", e1[0, 1] == 48521 and e2[0, 0] == 48521, (e1, e2))
    check("depth: background stays 0", e1[0, 2] == 0)
    check("depth: values clamp to 1..65535", passes.encode_depth(np.array([[0.5, 9.0]]), np.array([[True, True]]), near, far).tolist()
          == [[65535, 1]])
    n = passes.encode_normal(np.array([[[0, 0, 1], [1, 0, 0]]], float), np.array([[True, False]]))
    check("normal: +Z (toward the camera) encodes to (128, 128, 255); background is 0", n[0, 0].tolist() == [128, 128, 255]
          and n[0, 1].tolist() == [0, 0, 0], n)
    rgba = np.array([[[0.2, 0.4, 0.6, 0.0], [0.2, 0.4, 0.6, 1.0]]])
    k = passes.composite_key(rgba, (255, 0, 255))
    check("mannequin: alpha 0 gives the key exactly, alpha 1 the colour", k[0, 0].tolist() == [255, 0, 255]
          and k[0, 1].tolist() == [51, 102, 153], k)


def test_timing():
    ts = timing.source_times(33, 1, 25, 24, 16)
    check("timing: robot walk at 16 fps samples 1.0, 2.5, 4.0 and wraps to 1.0 at k = 16",
          ts[:3] == [1.0, 2.5, 4.0] and ts[16] == 1.0 and ts[4] == 7.0, ts[:5])
    check("timing: a one-shot holds its last frame", timing.source_times(20, 1, 25, 24, 16, loop=False)[-1] == 25)
    check("timing: a clip with b = a is refused", refusal(timing.source_time, 0, 5, 5, 24, 16) is not None)


def test_skeleton_draw():
    pts = [(10.5, 10.5), (40.5, 10.5), (70.5, 10.5)]
    limbs, cols = [[0, 1], [1, 2]], [[255, 0, 0], [0, 255, 0], [0, 0, 255]]
    img = passes.draw_skeleton(pts, [True, True, False], limbs, cols, 20, 80)
    check("skeleton: a visible limb is drawn in its colour x 0.6", img[10, 25].tolist() == [153, 0, 0])
    check("skeleton: a limb touching a hidden point draws nothing", img[10, 55].tolist() == [0, 0, 0])
    check("skeleton: a hidden point draws no disc", img[10, 70].tolist() == [0, 0, 0])
    check("skeleton: a visible point's disc is its colour", img[10, 40].tolist() == [0, 255, 0])
    check("skeleton: w = max(2, round(H / 80)) gives 6 at 480", passes.limb_width(480) == 6 and passes.limb_width(100) == 2)


def test_png(tmp):
    rgb = (np.arange(4 * 5 * 3) * 7 % 256).astype(np.uint8).reshape(4, 5, 3)
    g16 = (np.arange(20) * 3271).astype(np.uint16).reshape(4, 5)
    pngio.write_png(tmp / "a.png", rgb); pngio.write_png(tmp / "b.png", g16)
    check("png: 8-bit RGB reads back exactly", (np.asarray(Image.open(tmp / "a.png")) == rgb).all())
    check("png: 16-bit grey reads back exactly", (np.asarray(Image.open(tmp / "b.png")).astype(np.uint16) == g16).all())


def test_safety(tmp):
    rig = tmp / "rigs"; rig.mkdir(); tab = tmp / "tables"; tab.mkdir(); (tmp / "riglink").symlink_to(rig)
    (rig / "robot.glb").write_bytes(b""); (tab / "robot.json").write_text("{}")
    src = [rig / "robot.glb", tab / "robot.json"]
    for out, ok, label in ((rig, False, "the rig's folder"), (rig / "o", False, "inside it"), (tmp, False, "its parent"),
                           (tmp / "riglink", False, "a symlink to it"), (tab / "o", False, "inside the table's folder"),
                           (tmp / "o", True, "a sibling")):
        check(f"safety 1: output {label}: {'allowed' if ok else 'refused'}", may_write(out, src)[0] == ok)
    linked = tmp / "linked"; linked.mkdir(); (linked / "robot.glb").symlink_to(rig / "robot.glb")
    src2 = [linked / "robot.glb", tab / "robot.json"]
    check("safety 1: a symlinked rig file protects its target's folder", not may_write(rig / "o", src2)[0])
    check("safety 1: and the folder the symlink is in", not may_write(linked / "o", src2)[0])
    check("safety 1: a sibling of both is allowed", may_write(tmp / "o", src2)[0])
    good = "/tmp/tmp.ddGneVu9DM"
    check("safety 2: a whole mktemp path may be removed", may_remove_remote(good))
    for bad in ("/tmp", "/", "~", good + "/..", "/tmp/tmp.short", "/home/someone/tmp.ddGneVu9DM", "", good + "\n"):
        check(f"safety 2: {bad!r} may not be removed", not may_remove_remote(bad))


def test_runner_refusals(tmp):
    base = ["--rig", str(ROBOT_GLB), "--table", str(ROBOT_TABLE), "--clip", "walk", "--out", str(tmp / "o"), "--host", "no-such-host"]
    p = control_render.parser()
    for extra, word in ((["--directions", "north"], "north"), (["--size", "830x480"], "830"), (["--clip", "nowalk"], "nowalk")):
        a = p.parse_args(base + extra)
        msg = refusal(control_render.check, a, exc=control_render.Refusal)
        check(f"runner 4: {extra[0]} {extra[1]} is refused before any remote work", msg and word in msg, msg)
    a = p.parse_args(base[:-2] + ["--out", str(ROBOT_GLB.parent / "o"), "--host", "no-such-host"])
    msg = refusal(control_render.check, a, exc=control_render.Refusal)
    check("runner 1: an output inside the rig's folder is refused before any remote work", msg and "protected" in msg, msg)
    cl = control_render.classify_log
    check("runner 3: a log ending in the done marker passes", cl("x\nCONTROL_RENDER_DONE\n", "0") is None)
    check("runner 3: a log without the done marker fails", "lacks" in (cl("x\n", "0") or ""))
    check("runner 3: a non-zero exit fails", "exited 1" in (cl("x\nCONTROL_RENDER_DONE\n", "1") or ""))
    tb = "Traceback (most recent call last):\n  File x\nKeyError: 'head'\nError: script failed, file: 'r.py', exiting.\n"
    check("runner 3: a traceback quotes its exception line, not Blender's", cl(tb, "1") == "Blender raised: KeyError: 'head'",
          cl(tb, "1"))
    check("runner 3: a refusal line is reported as the reason", cl("CONTROL_RENDER_REFUSED: clip 'x' not in the rig\n", "2")
          == "clip 'x' not in the rig")
    a = p.parse_args(base + ["--clip", "nowalk"])
    msg = refusal(control_render.check, a, exc=control_render.Refusal)
    check("runner 3: a clip the GLB lacks is refused, listing its actions", msg and "idle" in msg and "walk" in msg, msg)


def test_remote_death(tmp):
    """A remote run whose connection dies mid-way: the runner reports it and still removes its folder, through the
    predicate; when the removal fails too, it names the folder left. ssh and scp are fakes: nothing leaves this host."""
    good, calls = "/tmp/tmp.ddGneVu9DM", []

    def fake_ssh(host, cmd, **kw):
        calls.append(cmd)
        if cmd == "mktemp -d":
            return subprocess.CompletedProcess(cmd, 0, good + "\n", "")
        if "blender" in cmd:
            return subprocess.CompletedProcess(cmd, 255, "", "Connection closed")
        if cmd.startswith("cat "):
            return subprocess.CompletedProcess(cmd, 0, "Fra:1 Mem:12M\n", "")
        if cmd.startswith("rm "):
            return subprocess.CompletedProcess(cmd, 255, "", "Connection refused")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    a = control_render.parser().parse_args(["--rig", str(ROBOT_GLB), "--table", str(ROBOT_TABLE), "--clip", "walk",
                                            "--out", str(tmp / "death"), "--host", "fake"])
    saved = control_render.ssh, control_render.subprocess
    control_render.ssh = fake_ssh
    control_render.subprocess = types.SimpleNamespace(run=lambda *x, **k: subprocess.CompletedProcess(x, 0, "", ""))
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            msg = refusal(control_render.run, a, exc=control_render.Refusal)
    finally:
        control_render.ssh, control_render.subprocess = saved
    check("runner: a run whose connection dies is reported as such", msg and "without an exit status" in msg, msg)
    check("runner: and the runner still removes exactly its mktemp folder", calls[-1] == f"rm -rf -- {good}", calls[-1:])
    check("runner: a removal that fails names the folder left", f"could not remove {good}" in err.getvalue(), err.getvalue())

    bad_calls = []                                           # mktemp printing something else: nothing is removed

    def bad_ssh(host, cmd, **kw):
        bad_calls.append(cmd)
        if cmd == "mktemp -d":
            return subprocess.CompletedProcess(cmd, 0, "/tmp\n", "")
        return subprocess.CompletedProcess(cmd, 0, "CONTROL_RENDER_DONE\n", "")

    control_render.ssh = bad_ssh
    control_render.subprocess = types.SimpleNamespace(run=lambda *x, **k: subprocess.CompletedProcess(x, 0, "", ""))
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            refusal(control_render.run, a, exc=control_render.Refusal)
    finally:
        control_render.ssh, control_render.subprocess = saved
    check("runner: a mktemp output that is not a whole temporary path is never removed",
          bad_calls[:1] == ["mktemp -d"] and not any(c.startswith("rm ") for c in bad_calls), bad_calls)


def test_funcontrol_graph():
    g = funcontrol_check.graph()
    ok, bad = funcontrol_check.pose_free(g)
    check("funcontrol: the acceptance graph holds no pose-estimator node", ok, bad)
    ctl = g["30"]["inputs"]
    wired = (g[ctl["control_video"][0]]["class_type"] == "GetVideoComponents"
             and g[g[ctl["control_video"][0]]["inputs"]["video"][0]]["inputs"]["file"] == "wi2790/skeleton.mp4"
             and g[ctl["ref_image"][0]]["inputs"]["image"] == "wi2790/mannequin_still.png" and g["30"]["class_type"] == "Wan22FunControlToVideo")
    check("funcontrol: our skeleton video is the control video and the mannequin still the reference", wired)
    g["90"] = {"class_type": "DWPreprocessor", "inputs": {}}
    ok, bad = funcontrol_check.pose_free(g)
    check("funcontrol: a graph with a DW-pose preprocessor is caught", not ok and bad == ["DWPreprocessor"], bad)


# --- integration -----------------------------------------------------------------------------------------------------

def run(out, pin, *extra):
    cmd = [sys.executable, str(HERE / "control_render.py"), "--rig", str(ROBOT_GLB), "--table", str(ROBOT_TABLE),
           "--clip", "walk", "--out", str(out), "--pin", pin, *extra]
    return subprocess.run(cmd, capture_output=True, text=True)


def remote_tmp():
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "ai2", "ls -d /tmp/tmp.* 2>/dev/null"], capture_output=True, text=True)
    return set(r.stdout.split())


def png(path):
    return np.asarray(Image.open(path))


def integration(tmp, pin):
    out = tmp / "walk"
    r = run(out, pin, "--directions", "down,left,up", "--frames", "33")
    check("integration: the walk renders", r.returncode == 0, r.stderr.strip()[-300:])
    if r.returncode:
        return
    rep = json.loads((out / "report.json").read_text())
    ok = True
    for d in ("down", "left", "up"):
        for p in ("skeleton", "depth", "normal", "mannequin"):
            files = sorted((out / d / p).glob("f_*.png"))
            ims = [Image.open(f) for f in files]
            ok &= len(files) == 33 and all(im.size == (832, 480) for im in ims)
            ok &= all(im.mode == ("I;16" if p == "depth" else "RGB") for im in ims)
    check("render 1: 33 files per pass per direction at 832x480; depth 16-bit, the others RGB", ok)
    ts = rep["source_times"]
    check("render 2: source times 1.0, 2.5, 4.0, wrapping to 1.0 at k = 16", ts[:3] == [1.0, 2.5, 4.0] and ts[16] == 1.0, ts[:4])

    idle = tmp / "idle"                                       # invariant: one framing per character, whatever the clip
    ri = subprocess.run([sys.executable, "-B", str(HERE / "control_render.py"), "--rig", str(ROBOT_GLB), "--table", str(ROBOT_TABLE),
                         "--clip", "idle", "--out", str(idle), "--pin", pin, "--directions", "down,left,up", "--frames", "1"],
                        capture_output=True, text=True)
    if ri.returncode == 0:
        rep_i = json.loads((idle / "report.json").read_text())
        same = (rep_i["framing"] == rep["framing"]
                and all(rep_i["directions"][d]["camera"] == rep["directions"][d]["camera"] for d in ("down", "left", "up")))
        check("invariant: walk and idle share one framing (target, box height, camera scale)", same,
              (rep["framing"]["box_height"], rep_i["framing"]["box_height"]))
    else:
        check("invariant: the idle clip renders", False, ri.stderr.strip()[-200:])

    kp = {d: json.loads((out / d / "keypoints.json").read_text())["frames"] for d in ("down", "left", "up")}
    f0 = {d: kp[d][0]["points"] for d in kp}
    check("cameras 2: in down, the right shoulder is left of the left shoulder", f0["down"][2]["x"] < f0["down"][5]["x"],
          (f0["down"][2]["x"], f0["down"][5]["x"]))
    check("cameras 2: in left, the nose is left of the neck", f0["left"][0]["x"] < f0["left"][1]["x"])
    check("cameras 2: in down, nose above neck and right ankle below right hip (y downward)",
          f0["down"][0]["y"] < f0["down"][1]["y"] and f0["down"][10]["y"] > f0["down"][8]["y"])
    oof = sum(sum(rep["directions"][d]["out_of_frame"]) for d in kp)
    edge = any(png(f)[[0, -1]].any() for d in kp for f in (out / d / "depth").glob("f_*.png"))
    check("cameras 3: no keypoint leaves the frame and no figure touches the top or bottom row", oof == 0 and not edge, (oof, edge))

    dd = rep["directions"]["down"]; near, far = dd["near"], dd["far"]
    check("render 3: one near and far per direction", all(isinstance(rep["directions"][d]["near"], float) for d in kp))
    errs = []
    for k in (0, 4, 8, 12):
        nose = kp["down"][k]["points"][0]
        v = int(png(out / "down" / "depth" / f"f_{k:04d}.png")[int(nose["y"]), int(nose["x"])])
        want = int(passes.encode_depth(np.array([nose["depth"]]), np.array([True]), near, far)[0])
        errs.append(abs(v - want))
    check("render 3: the nose pixel's depth matches its recorded depth within 1% (frames 0, 4, 8, 12)",
          max(errs) <= 655, errs)
    check("render 3: background depth is 0", all((png(f)[png(f) > 0].size < png(f).size) for f in (out / "down" / "depth").glob("f_000*.png")))

    nok = True; meds = {}
    for d in kp:
        for f in sorted((out / d / "normal").glob("f_*.png"))[:4]:
            n = png(f); fig = png(out / d / "depth" / f.name) > 0
            b = n[..., 2][fig]
            nok &= (b >= 128).mean() >= 0.95 and (n[~fig] == 0).all()
            meds.setdefault(d, []).append(float(np.median(b)))
    check("render 4: >=95% of figure normals have B >= 128, background 0", nok)
    check("render 4: median B >= 160 in down and left", min(meds["down"] + meds["left"]) >= 160, meds)
    agree = {d: [normal_axes_agree(png(out / d / "depth" / f.name), png(f)) for f in sorted((out / d / "normal").glob("f_*.png"))[:4]]
             for d in kp}
    check("render 4: normal X runs right and Y up: they agree with the depth pass's slopes in >= 90% of sampled pixels",
          all(min(ax, ay) >= 0.9 for v in agree.values() for ax, ay in v),
          {d: [(round(ax, 3), round(ay, 3)) for ax, ay in v] for d, v in agree.items()})

    mok = True
    for d in kp:
        for f in sorted((out / d / "mannequin").glob("f_*.png"))[:4]:
            m = png(f); fig = png(out / d / "depth" / f.name) > 0
            far_bg = ~dilate(fig, 2)
            mok &= (m[far_bg] == [255, 0, 255]).all()
    check("render 5: every pixel 2 px or more from the figure is exactly the key colour", mok)
    cl = REPO / "2d" / "cliptools"
    mat = tmp / "matted"
    r2 = subprocess.run([str(cl / ".venv" / "bin" / "python"), str(cl / "cliptools.py"), "matte", str(out / "down" / "mannequin"),
                         str(mat)], capture_output=True, text=True)
    cok = r2.returncode == 0
    if cok:
        for f in sorted((out / "down" / "mannequin").glob("f_*.png"))[:8]:
            al = png(mat / f.name)[..., 3]; fig = png(out / "down" / "depth" / f.name) > 0
            cok &= (al[~dilate(fig, 2)] == 0).all() and (al[erode(fig, 2)] == 255).all()
    check("render 5: cliptools matte clears the background and keeps the figure's interior", cok, r2.stderr.strip()[-200:])

    r_ = 0.6 * passes.limb_width(480)
    sok, checked = True, 0
    for d in kp:
        for fr in kp[d][:8]:
            img = png(out / d / "skeleton" / f"f_{fr['k']:04d}.png")
            pts = fr["points"]
            for p in pts:
                if not p["visible"]:
                    continue
                later = [q for q in pts[p["index"] + 1:] if q["visible"]]
                dist = [(math.hypot(q["x"] - p["x"], q["y"] - p["y"]), q["index"]) for q in later]
                px = img[int(p["y"]), int(p["x"])].tolist()
                if all(dd_ > r_ + 1 for dd_, _ in dist):
                    sok &= px == list(COLOURS[p["index"]]); checked += 1
                elif any(dd_ <= r_ - 1 for dd_, _ in dist):
                    j = max(i for dd_, i in dist if dd_ <= r_ - 1)
                    sok &= px == list(COLOURS[j]); checked += 1
    check("render 6: visible keypoints hold their (or the covering later point's) colour", sok and checked > 100, checked)
    up = png(out / "up" / "skeleton" / "f_0000.png")
    hidden_ok = True
    for i in (0, 14, 15):
        y, x = int(f0["up"][i]["y"]), int(f0["up"][i]["x"])
        patch = up[max(0, y - 4):y + 5, max(0, x - 4):x + 5].reshape(-1, 3).tolist()
        hidden_ok &= list(COLOURS[i]) not in patch
    check("render 6: in up, no nose or eye disc is drawn", hidden_ok and not any(f0["up"][i]["visible"] for i in (0, 14, 15)))
    a, b = f0["down"][1], f0["down"][5]
    mid = png(out / "down" / "skeleton" / "f_0000.png")[int((a["y"] + b["y"]) / 2), int((a["x"] + b["x"]) / 2)].tolist()
    check("render 6: limb 1's midpoint in down is (153, 51, 0)", mid == [153, 51, 0], mid)

    st = out / "down" / "still"
    have = all((st / f"{p}.png").is_file() for p in ("skeleton", "depth", "normal", "mannequin")) and (st / "keypoints.json").is_file()
    sk = json.loads((st / "keypoints.json").read_text())["points"] if have else []
    sv = int(png(st / "depth.png")[int(sk[0]["y"]), int(sk[0]["x"])]) if have else -1
    sw = int(passes.encode_depth(np.array([sk[0]["depth"]]), np.array([True]), near, far)[0]) if have else 0
    check("render 7: the still holds four images and keypoints, its depth on the sequence's range", have and abs(sv - sw) <= 655,
          (sv, sw))

    before = remote_tmp()
    r = run(tmp / "raise", pin, "--frames", "3", "--debug-raise")
    check("runner 3: an injected fault exits non-zero quoting the traceback's last line",
          r.returncode != 0 and "debug-raise" in r.stderr, r.stderr.strip()[-200:])
    check("runner 3: and its remote folder is gone", remote_tmp() <= before, remote_tmp() - before)

    o = tmp / "pose_hips"                                      # a still whose pose leaves the sequence's depth range
    r = run(o, pin, "--frames", "1", "--debug-pose", "hips:60:x")
    if r.returncode == 0:
        rr = json.loads((o / "report.json").read_text())["directions"]["down"]
        depths = [p["depth"] for p in json.loads((o / "down" / "still" / "keypoints.json").read_text())["points"]]
        seq = [p["depth"] for p in json.loads((o / "down" / "keypoints.json").read_text())["frames"][0]["points"]]
        check("render 7: the depth range covers a still posed beyond the sequence (hips tilted 60)",
              rr["near"] <= min(depths) and max(depths) <= rr["far"] and (min(depths) < min(seq) or max(depths) > max(seq)),
              (round(rr["near"], 3), round(min(depths), 3), round(max(depths), 3), round(rr["far"], 3)))
    else:
        check("render 7: the hips-turned still renders", False, r.stderr.strip()[-200:])

    r = run(tmp / "still_out", pin, "--frames", "1", "--still-frame", "30")
    check("render 7: a still frame outside the clip (30 of 1..25) is refused, naming it", r.returncode != 0
          and "still frame 30" in r.stderr and "1.0..25.0" in r.stderr, r.stderr.strip()[-200:])

    o = tmp / "tight"                                            # fill 1.6: the feet and the head leave the frame
    r = run(o, pin, "--frames", "1", "--fill", "1.6")
    if r.returncode == 0:
        pts = json.loads((o / "down" / "keypoints.json").read_text())["frames"][0]["points"]
        gone = [p for p in pts if not p["in_frame"]]
        rep_oof = json.loads((o / "report.json").read_text())["directions"]["down"]["out_of_frame"]
        check("edge: keypoints outside the frame are counted, drawn as hidden, and the run continues",
              len(gone) >= 2 and rep_oof == [len(gone)] and not any(p["visible"] for p in gone),
              ([p["name"] for p in gone], rep_oof))
    else:
        check("edge: a run with keypoints outside the frame continues", False, r.stderr.strip()[-200:])

    src = tmp / "blend_src"                                      # a .blend saved from the GLB as loaded
    r = run(src, pin, "--frames", "1", "--debug-save-blend")
    blend = src / "rig.blend"
    if r.returncode == 0 and blend.is_file():
        o = tmp / "blend_run"
        r = run(o, pin, "--frames", "1", "--rig", str(blend))
        ok = r.returncode == 0
        if ok:
            ka, kb = (json.loads((x / "down" / "still" / "keypoints.json").read_text())["points"] for x in (src, o))
            ra, rb = (json.loads((x / "report.json").read_text()) for x in (src, o))
            ok = (sorted(rb["meshes"]) == sorted(ra["meshes"]) and len(rb["meshes"]) == 22
                  and max(abs(p["x"] - q["x"]) + abs(p["y"] - q["y"]) for p, q in zip(ka, kb)) < 1e-3)
        check("edge: a .blend rig loads by appending, finds the armature and plays its clip as the GLB does", ok,
              r.stderr.strip()[-200:])
        r = run(tmp / "blend_nowalk", pin, "--frames", "1", "--rig", str(blend), "--clip", "nowalk")
        check("edge: a clip the .blend lacks is refused on ai2, listing its actions", r.returncode != 0 and "nowalk" in r.stderr
              and "walk" in r.stderr.replace("nowalk", "") and "idle" in r.stderr, r.stderr.strip()[-200:])
    else:
        check("edge: the GLB saves as a .blend fixture", False, r.stderr.strip()[-200:])

    for bone in ("head", "neck"):
        o = tmp / f"pose_{bone}"
        r = run(o, pin, "--frames", "1", "--debug-pose", f"{bone}:90")
        pts = json.loads((o / "down" / "still" / "keypoints.json").read_text())["points"] if r.returncode == 0 else None
        check(f"visibility: {bone} turned 90 left at the still: nose shown, left eye hidden (Blender's pose matrices)",
              pts is not None and pts[0]["visible"] and not pts[15]["visible"], pts and [(p["visible"], p["dot"]) for p in (pts[0], pts[15])])
        if bone == "head" and pts:
            check("visibility: the turned head's nose lies on the character's left (x < -0.04)", pts[0]["world"][0] < -0.04,
                  pts[0]["world"])


def normal_axes_agree(depth, normal):
    """Shares of figure pixels whose normal X and Y signs agree with the depth pass's slopes. Depth is near = white: a
    surface turned to +X (right) recedes toward +x, so its value falls; image y runs down while camera +Y is up, so a
    surface turned up comes nearer toward +y. Steep slopes (> 2000) are edges between parts and are skipped."""
    d = depth.astype(float); fig = d > 0
    nx, ny = normal[..., 0] / 255.0 * 2 - 1, normal[..., 1] / 255.0 * 2 - 1
    gx, gy = np.zeros_like(d), np.zeros_like(d)
    gx[:, 1:-1] = d[:, 2:] - d[:, :-2]; gy[1:-1, :] = d[2:, :] - d[:-2, :]
    inx, iny = np.zeros_like(fig), np.zeros_like(fig)
    inx[:, 1:-1] = fig[:, 2:] & fig[:, :-2] & fig[:, 1:-1]; iny[1:-1, :] = fig[2:, :] & fig[:-2, :] & fig[1:-1, :]
    sx = inx & (np.abs(nx) > 0.3) & (np.abs(gx) > 4) & (np.abs(gx) < 2000)
    sy = iny & (np.abs(ny) > 0.3) & (np.abs(gy) > 4) & (np.abs(gy) < 2000)
    if sx.sum() < 500 or sy.sum() < 500:
        return 0.0, 0.0
    return float(np.mean(np.sign(nx[sx]) == -np.sign(gx[sx]))), float(np.mean(np.sign(ny[sy]) == np.sign(gy[sy])))


def dilate(mask, n):
    m = mask.copy()
    for _ in range(n):
        p = np.pad(m, 1)
        m = p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:] | p[:-2, :-2] | p[:-2, 2:] | p[2:, :-2] | p[2:, 2:]
    return m


def erode(mask, n):
    return ~dilate(~mask, n)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--integration", action="store_true"); ap.add_argument("--pin", default="")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        test_vendor(); test_imports(); test_table(); test_armature(); test_custom_draw(); test_cameras(); test_visibility()
        test_depth_and_normals(); test_timing(); test_skeleton_draw(); test_png(tmp); test_safety(tmp)
        test_runner_refusals(tmp); test_remote_death(tmp); test_funcontrol_graph()
        if a.integration:
            integration(tmp, a.pin)
    failed = _results.count(False)
    print(f"\n{len(_results) - failed}/{len(_results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
