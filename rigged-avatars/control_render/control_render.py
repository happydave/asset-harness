#!/usr/bin/env python3
"""Render control passes for a rig, a clip and camera directions on ai2, from ai, in one command:

    python control_render.py --rig R.glb --table tables/robot.json --clip walk --directions down,left --out OUT \
        --pin "taskset -c 28-31"

Copies the Blender script and its modules, the rig and the table to a fresh `mktemp -d` folder on the host, runs
Blender 5.2 there under the reeve `pin:` prefix, copies the outputs back to OUT and removes the remote folder. Exits
non-zero, naming the cause, on a refusal, a Blender error, or a log without CONTROL_RENDER_DONE.
"""
import argparse
import json
import re
import shlex
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cameras  # noqa: E402
from safety import may_remove_remote, may_write  # noqa: E402

MODULES = ["render_control.py", "cameras.py", "keypoints.py", "passes.py", "pngio.py", "timing.py",
           "vendor/__init__.py", "vendor/comfy_sprite_lab/__init__.py", "vendor/comfy_sprite_lab/coco18.py"]
BLENDER = "~/blender-5.2/blender"
DONE = "CONTROL_RENDER_DONE"


class Refusal(Exception):
    pass


def glb_actions(path):
    """Animation names in a .glb's JSON chunk, or None for other rig files (read on the host instead)."""
    data = Path(path).read_bytes()
    if data[:4] != b"glTF":
        return None
    length, kind = struct.unpack("<II", data[12:20])
    doc = json.loads(data[20:20 + length].decode())
    return [a.get("name", f"animation_{i}") for i, a in enumerate(doc.get("animations", []))]


def check(a):
    """Refusals that need no remote work. Returns the parsed size."""
    for d in a.directions.split(","):
        try:
            cameras.direction(d)
        except ValueError as e:
            raise Refusal(str(e))
    try:
        w, h = (int(v) for v in a.size.lower().split("x"))
    except ValueError:
        raise Refusal(f"size {a.size!r}: use WxH")
    if w % 16 or h % 16:
        raise Refusal(f"size {w}x{h}: both sides must be multiples of 16 (Wan's sizes)")
    if a.frames < 1 or a.fps <= 0:
        raise Refusal("frames must be at least 1 and fps above 0")
    for p in (a.rig, a.table):
        if not Path(p).is_file():
            raise Refusal(f"{p}: not a file")
    ok, reason = may_write(a.out, [a.rig, a.table])
    if not ok:
        raise Refusal(f"refusing to write: {reason}")
    actions = glb_actions(a.rig)
    if actions is not None and a.clip not in actions:
        raise Refusal(f"clip {a.clip!r} not in {a.rig}; its actions are: {', '.join(sorted(actions))}")
    return w, h


def classify_log(log, exit_code):
    """The reason a remote run failed, or None. Checked in this order: a refusal the script printed, a traceback (quoting
    its exception line), no exit status (`?`, the connection died), a non-zero exit, a missing done marker."""
    lines = log.splitlines()
    refused = [l for l in lines if l.startswith("CONTROL_RENDER_REFUSED:")]
    if refused:
        return refused[-1].split(":", 1)[1].strip()
    if "Traceback" in log:
        # An exception line names its class (`RuntimeError: …`); Blender's bare "Error: script failed" has none.
        raised = [l for l in lines if re.match(r"^[A-Za-z_][\w.]*(Error|Exception)\b.*: ", l)]
        return f"Blender raised: {raised[-1].strip() if raised else 'see the log'}"
    if exit_code == "?":
        return "the remote run ended without an exit status (the connection or the host died)"
    if exit_code != "0":
        return f"Blender exited {exit_code}"
    if DONE not in log:
        return f"Blender's log lacks {DONE}"
    return None


def ssh(host, cmd, **kw):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", host, cmd], capture_output=True, text=True, **kw)


def run(a):
    check(a)
    made = ssh(a.host, "mktemp -d")
    if made.returncode != 0:
        raise Refusal(f"mktemp on {a.host} failed: {made.stderr.strip()}")
    remote = made.stdout[:-1] if made.stdout.endswith("\n") else made.stdout
    if not may_remove_remote(remote):
        raise Refusal(f"mktemp on {a.host} printed {remote!r}, not a temporary folder this runner will use")
    try:
        ssh(a.host, f"mkdir -p {remote}/vendor/comfy_sprite_lab {remote}/out", check=True)
        for m in MODULES:
            subprocess.run(["scp", "-q", str(HERE / m), f"{a.host}:{remote}/{m}"], check=True)
        rig_name, table_name = "rig" + Path(a.rig).suffix.lower(), "table.json"
        subprocess.run(["scp", "-q", a.rig, f"{a.host}:{remote}/{rig_name}"], check=True)
        subprocess.run(["scp", "-q", a.table, f"{a.host}:{remote}/{table_name}"], check=True)
        opts = ["--rig", rig_name, "--table", table_name, "--clip", a.clip, "--out", "out", "--directions", a.directions,
                "--size", a.size, "--fps", str(a.fps), "--frames", str(a.frames), "--fill", str(a.fill), "--key", a.key,
                "--projection", a.projection, "--elevation", str(a.elevation), "--focal", str(a.focal),
                "--engine", a.engine, "--threads", str(a.threads)]
        if a.still_frame is not None:
            opts += ["--still-frame", str(a.still_frame)]
        if a.one_shot:
            opts.append("--one-shot")
        if a.debug_raise:
            opts.append("--debug-raise")
        if a.debug_pose:
            opts += ["--debug-pose", a.debug_pose]
        if a.debug_save_blend:
            opts.append("--debug-save-blend")
        cmd = (f"cd {remote} && {a.pin} {BLENDER} -b --python-exit-code 1 --python render_control.py -- "
               + " ".join(shlex.quote(o) for o in opts) + " > blender.log 2>&1; echo EXIT=$?")
        res = ssh(a.host, cmd)
        log = ssh(a.host, f"cat {remote}/blender.log").stdout
        exit_code = res.stdout.strip().rsplit("EXIT=", 1)[-1] if "EXIT=" in res.stdout else "?"
        out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
        (out / "blender.log").write_text(log)
        problem = classify_log(log, exit_code)
        if problem:
            raise Refusal(f"{problem} (host {a.host}; log in {out / 'blender.log'})")
        subprocess.run(["scp", "-q", "-r", f"{a.host}:{remote}/out/.", str(out)], check=True)
        return json.loads((out / "report.json").read_text())
    finally:
        if may_remove_remote(remote):
            rm = ssh(a.host, f"rm -rf -- {shlex.quote(remote)}")
            if rm.returncode != 0:
                print(f"control_render: could not remove {remote} on {a.host}: {rm.stderr.strip()}", file=sys.stderr)
        else:
            print(f"control_render: left {remote!r} on {a.host}; it is not a path this runner removes", file=sys.stderr)


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rig", required=True); ap.add_argument("--table", required=True)
    ap.add_argument("--clip", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--directions", default="down", help=f"comma-separated: {', '.join(cameras.DIRECTIONS)}")
    ap.add_argument("--size", default="832x480"); ap.add_argument("--fps", type=float, default=16)
    ap.add_argument("--frames", type=int, default=81)
    ap.add_argument("--still-frame", type=float, help="source frame for the posed still (default: the clip's start)")
    ap.add_argument("--one-shot", action="store_true", help="hold the last frame instead of looping")
    ap.add_argument("--fill", type=float, default=0.8, help="share of the frame height the rest pose fills")
    ap.add_argument("--key", default="magenta", choices=["magenta", "green"])
    ap.add_argument("--projection", default="ortho", choices=["ortho", "persp"])
    ap.add_argument("--elevation", type=float, default=cameras.DIMETRIC_ELEVATION)
    ap.add_argument("--focal", type=float, default=50.0, help="perspective focal length in mm")
    ap.add_argument("--engine", default="cycles", choices=["cycles", "eevee"],
                    help="cycles: CPU only, a cores claim is enough; eevee: needs the GPU in the claim")
    ap.add_argument("--threads", type=int, default=4, help="Cycles threads; match the claim's cores")
    ap.add_argument("--host", default="ai2"); ap.add_argument("--pin", default="", help="the reeve claim's pin: prefix")
    ap.add_argument("--debug-raise", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--debug-pose", help=argparse.SUPPRESS)
    ap.add_argument("--debug-save-blend", action="store_true", help=argparse.SUPPRESS)
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        rep = run(a)
    except Refusal as e:
        print(f"control_render: {e}", file=sys.stderr)
        return 2
    print(json.dumps({d: {k: v[k] for k in ("near", "far", "render_seconds")} for d, v in rep["directions"].items()}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
