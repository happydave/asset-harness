#!/usr/bin/env python3
"""Animate an Aldmark video: every shot's chosen still becomes a chained Wan clip, then a render.

For each shot of videos/<song>/<song>_video.manifest.json, chain_clip.py extends videos/<song>/clips/
shotNN one link at a time (links already on disk are reused) until the clip covers the shot's window.
Before each link it checks the time budget and that the work item still holds a live claim on ai2.
When every shot has its clip, it writes <song>_animated.manifest.json (the stills manifest with each
shot a video, candidates cleared) and renders <song>_animated.mp4. A post move named in POST is
applied to that shot's clip before the render. At the end it restarts ComfyUI on ai2 if its queue is
empty, since a Wan job slows every later image or song job until a restart.

    python3 aldmark_animate.py aldmark_die_feuerkette --budget-min 105 --wi 2472
"""
import argparse
import json
import math
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROTO = HERE.parents[1]
sys.path.insert(0, str(PROTO))
import manifest as M  # noqa: E402
import render as R  # noqa: E402

FPS, FRAMES = 16, 97
LINK_S = FRAMES / FPS
LINK_MIN = 12.0
SERVER = "http://ai2:8188"

# A slow look up from the lower frame to the near tower's fire (owner, 2026-10-23): a zoompan over
# the generated clip, so the move is exact and invents nothing.
POST = {
    ("aldmark_die_feuerkette", 0): {"z0": 1280 / 1088, "z1": 1280 / 900, "x0": 0.5, "x1": 0.40,
                                    "y0": 1.0, "y1": 0.0},
}


def links_on_disk(stem: Path) -> int:
    return len(list((stem.parent / f"{stem.name}_links").glob("link*.mp4")))


def claim_live(wi: str) -> bool:
    return subprocess.run(["reeve", "claims", "ai2", "--wi", wi], capture_output=True).returncode == 0


def queue_empty() -> bool:
    with urllib.request.urlopen(f"{SERVER}/queue", timeout=10) as r:
        q = json.load(r)
    return not q["queue_running"] and not q["queue_pending"]


def post_move(src: Path, dst: Path, window: float, p: dict) -> None:
    """Tilt/zoom across the shot window: zoom z0->z1, centre x0->x1 and y0->y1 (0 top .. 1 bottom
    of the free range), eased; held at the end past the window."""
    n = max(1, round(window * FPS))
    e = f"(st(0,min(on/{n},1));ld(0)*ld(0)*(3-2*ld(0)))"
    z = f"({p['z0']}+({p['z1']}-{p['z0']})*{e})"
    x = f"(iw-iw/zoom)*({p['x0']}+({p['x1']}-{p['x0']})*{e})"
    y = f"(ih-ih/zoom)*({p['y0']}+({p['y1']}-{p['y0']})*{e})"
    vf = f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s=1280x720:fps={FPS}"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-vf", vf,
                    "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(dst)], check=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("song")
    ap.add_argument("--budget-min", type=float, default=105)
    ap.add_argument("--wi", default="2472")
    ap.add_argument("--no-restart", action="store_true")
    args = ap.parse_args()
    t0 = time.time()
    run = HERE / "videos" / args.song
    man_path = run / f"{args.song}_video.manifest.json"
    m = json.loads(man_path.read_text())
    motions = json.loads((HERE / "motions" / f"{args.song}.json").read_text())["motions"]
    assert len(motions) == len(m["shots"]), "one motion prompt per shot"
    clips = run / "clips"
    clips.mkdir(exist_ok=True)
    song_no = ["aldmark_die_feuerkette", "aldmark_namen_im_stein", "aldmark_doon_in_the_deep"].index(args.song)
    stopped = None
    for s in m["shots"]:
        i = s["index"]
        window = s["t_end"] - s["t_start"]
        need = math.ceil(window / LINK_S)
        stem = clips / f"shot{i:02d}"
        have = links_on_disk(stem)
        if have >= need and stem.with_suffix(".mp4").exists():
            continue
        for n in range(max(have, 0) + 1, need + 1):
            left = args.budget_min - (time.time() - t0) / 60
            if left < LINK_MIN:
                stopped = f"budget: {left:.0f} min left before shot {i} link {n}"
                break
            if not claim_live(args.wi):
                stopped = f"no live claim on ai2 for WI {args.wi} before shot {i} link {n}"
                break
            seed = 3000 + song_no * 200 + i * 10
            print(f"== shot {i} link {n}/{need} (window {window:.1f}s) seed {seed}", flush=True)
            r = subprocess.run([sys.executable, str(PROTO / "chain_clip.py"), "--image", str(run / s["asset"]),
                                "--links", str(n), "--width", "1280", "--height", "720", "--seed", str(seed),
                                "--out", str(stem), "--prompt", motions[i]], capture_output=True, text=True)
            tail = [l for l in r.stdout.splitlines() + r.stderr.splitlines() if "waiting" not in l][-2:]
            print("   " + " | ".join(tail), flush=True)
            if links_on_disk(stem) < n:
                stopped = f"shot {i} link {n} was not produced (exit {r.returncode})"
                break
        if stopped:
            break
    done = all(links_on_disk(clips / f"shot{s['index']:02d}") >= math.ceil((s["t_end"] - s["t_start"]) / LINK_S)
               and (clips / f"shot{s['index']:02d}.mp4").exists() for s in m["shots"])
    if done:
        am = json.loads(man_path.read_text())
        for s in am["shots"]:
            i = s["index"]
            clip = clips / f"shot{i:02d}.mp4"
            p = POST.get((args.song, i))
            if p:
                moved = clips / f"shot{i:02d}_moved.mp4"
                post_move(clip, moved, s["t_end"] - s["t_start"], p)
                clip = moved
            s["kind"], s["asset"] = "video", str(clip.relative_to(run))
            s["kb"], s["candidates"], s["pick"] = {"zoom": "none", "pan": "c"}, [], None
        am["notes"] = (am.get("notes") or "") + "; animated: every shot a chained Wan clip (aldmark WI 2472)"
        ap_ = run / f"{args.song}_animated.manifest.json"
        ap_.write_text(json.dumps(am, indent=2) + "\n")
        R.render(M.from_json(ap_.read_text()), run, run / f"{args.song}_animated.mp4", run / "work-animated")
        print(f"-> {run / (args.song + '_animated.mp4')}", flush=True)
    else:
        print(f"stopped: {stopped}", flush=True)
    if not args.no_restart:
        if queue_empty():
            rc = subprocess.run(["ssh", "ai2", "sudo -n /usr/bin/systemctl restart comfyui.service"],
                                stdin=subprocess.DEVNULL).returncode
            print(f"comfyui restart: exit {rc}", flush=True)
        else:
            print("comfyui restart skipped: queue not empty", flush=True)
    print(f"elapsed {(time.time() - t0) / 60:.1f} min", flush=True)
    return 0 if done else 3


if __name__ == "__main__":
    sys.exit(main())
