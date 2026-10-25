#!/usr/bin/env python3
"""Animate an Aldmark video: every shot's chosen still becomes a chained Wan clip, then a render.

For each shot of videos/<song>/<song>_video.manifest.json, chain_clip.py extends videos/<song>/clips/
shotNN one link at a time (links already on disk are reused) until the clip covers the shot's window.
Before each link it checks the time budget and that the work item still holds a live claim on ai2.
When every shot has its clip, it writes <song>_animated.manifest.json (the stills manifest with each
shot a video, candidates cleared) and renders <song>_animated.mp4. A post move named in POST is
applied to that shot's clip before the render. A shot in MATCH gets several candidates for each link
after its first, and keeps the one whose motion best continues the link before it (seam_match.py in the
cinematic-engine repository). A shot in LOOP gets that many links, looped with crossfades to fill its
window, instead of a long chain that drifts. At the end it restarts ComfyUI on ai2 if its queue is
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


# A link whose every sampled frame is at or below this mean luma (16 is black in limited range) is
# black: Wan returned nothing, and a link chained from it starts from black too.
BLACK_YAVG = 17.0
BLACK_RETRY_SEED_OFFSET = 1000


def is_black(link: Path) -> bool:
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(link), "-vf",
                        "select='not(mod(n,24))',signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
                        "-f", "null", "-"], capture_output=True, text=True)
    vals = [float(l.split("=")[1]) for l in r.stdout.splitlines() if "YAVG=" in l]
    return bool(vals) and max(vals) <= BLACK_YAVG


def quarantine(stem: Path, n: int, run: Path, attempt: int) -> None:
    """Move a black link n, the seam frames cut from it and the shot's concat aside."""
    work = stem.parent / f"{stem.name}_links"
    dest = run / "quarantine" / f"{stem.name}_link{n:02d}_try{attempt}"
    dest.mkdir(parents=True, exist_ok=True)
    for p in [work / f"link{n:02d}.mp4", *work.glob(f"seam{n:02d}_*.png"), stem.with_suffix(".mp4")]:
        if p.exists():
            p.rename(dest / p.name)

# Shots whose crowds or walkers must keep their direction across a join: candidates per link.
MATCH = {("aldmark_namen_im_stein", 7): 3, ("aldmark_doon_in_the_deep", 2): 3}
# Static shots too long for a chain that holds its look: links generated, then looped.
LOOP = {("aldmark_doon_in_the_deep", 12): 2}
LOOP_XFADE = 1.0
SEAM_MATCH = [str(Path.home() / "Documents/projects/cinematic-engine/.venv/bin/python"),
              str(Path.home() / "Documents/projects/cinematic-engine/tools/seam_match.py")]


def links_needed(song: str, i: int, window: float) -> int:
    return LOOP.get((song, i), math.ceil(window / LINK_S))


def loop_clip(src: Path, dst: Path, window: float) -> None:
    """Repeat src with LOOP_XFADE-second crossfades between copies until it covers the window."""
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                "csv=p=0", str(src)], capture_output=True, text=True).stdout)
    step = dur - LOOP_XFADE
    copies = max(1, math.ceil((window + 0.5 - LOOP_XFADE) / step))
    if copies == 1:
        subprocess.run(["cp", str(src), str(dst)], check=True)
        return
    parts = [f"[0:v]split={copies}" + "".join(f"[c{k}]" for k in range(copies))]
    prev = "c0"
    for k in range(1, copies):
        out = f"x{k}"
        parts.append(f"[{prev}][c{k}]xfade=transition=fade:duration={LOOP_XFADE}:offset={k * step:.3f}[{out}]")
        prev = out
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-filter_complex", ";".join(parts),
                    "-map", f"[{prev}]", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(dst)], check=True)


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
        need = links_needed(args.song, i, window)
        stem = clips / f"shot{i:02d}"
        have = links_on_disk(stem)
        if have >= need and stem.with_suffix(".mp4").exists():
            continue
        if have >= need:
            # Every link is on disk but the joined clip is not (moved aside with a later link): rejoin.
            subprocess.run([sys.executable, str(PROTO / "chain_clip.py"), "--image", str(run / s["asset"]),
                            "--links", str(need), "--width", "1280", "--height", "720", "--seed", "0",
                            "--out", str(stem), "--prompt", motions[i]], capture_output=True, text=True)
            print(f"== shot {i}: rejoined {need} links", flush=True)
            continue
        for n in range(max(have, 0) + 1, need + 1):
            left = args.budget_min - (time.time() - t0) / 60
            if left < LINK_MIN:
                stopped = f"budget: {left:.0f} min left before shot {i} link {n}"
                break
            if not claim_live(args.wi):
                stopped = f"no live claim on ai2 for WI {args.wi} before shot {i} link {n}"
                break
            k_cands = MATCH.get((args.song, i), 1) if n > 1 else 1
            if k_cands > 1 and left < LINK_MIN * k_cands:
                stopped = f"budget: {left:.0f} min left, {k_cands} candidates needed for shot {i} link {n}"
                break
            link = stem.parent / f"{stem.name}_links" / f"link{n:02d}.mp4"
            cand_dir = stem.parent / f"{stem.name}_candidates" / f"link{n:02d}"
            made = []
            for k in range(k_cands):
                base = 3000 + song_no * 200 + i * 10 + 100 * k
                r = None
                for attempt, offset in enumerate((0, BLACK_RETRY_SEED_OFFSET)):
                    seed = base + offset
                    print(f"== shot {i} link {n}/{need} (window {window:.1f}s) seed {seed}"
                          + (f" candidate {k + 1}/{k_cands}" if k_cands > 1 else ""), flush=True)
                    r = subprocess.run([sys.executable, str(PROTO / "chain_clip.py"), "--image", str(run / s["asset"]),
                                        "--links", str(n), "--width", "1280", "--height", "720", "--seed", str(seed),
                                        "--out", str(stem), "--prompt", motions[i]], capture_output=True, text=True)
                    tail = [l for l in r.stdout.splitlines() + r.stderr.splitlines() if "waiting" not in l][-2:]
                    print("   " + " | ".join(tail), flush=True)
                    if not link.exists() or not is_black(link):
                        break
                    quarantine(stem, n, run, attempt)
                    print(f"   link {n} came out black; moved aside", flush=True)
                if k_cands > 1 and link.exists():
                    cand_dir.mkdir(parents=True, exist_ok=True)
                    dest = cand_dir / f"link{n:02d}_seed{seed}.mp4"
                    link.rename(dest)
                    stem.with_suffix(".mp4").unlink(missing_ok=True)
                    made.append(dest)
            if k_cands > 1 and made:
                prev = stem.parent / f"{stem.name}_links" / f"link{n - 1:02d}.mp4"
                res = json.loads(subprocess.run(SEAM_MATCH + [str(prev), *map(str, made)],
                                                capture_output=True, text=True, check=True).stdout)
                (cand_dir / "seam_match.json").write_text(json.dumps(res, indent=1) + "\n")
                best = Path(res[0]["candidate"])
                print("   seam match: " + "; ".join(f"{Path(c['candidate']).name} dir {c['direction']} speed "
                                                    f"{c['speed_ratio']}" for c in res) + f" -> {best.name}", flush=True)
                subprocess.run(["cp", str(best), str(link)], check=True)
                subprocess.run([sys.executable, str(PROTO / "chain_clip.py"), "--image", str(run / s["asset"]),
                                "--links", str(n), "--width", "1280", "--height", "720", "--seed", "0",
                                "--out", str(stem), "--prompt", motions[i]], capture_output=True, text=True)
            if links_on_disk(stem) < n:
                stopped = f"shot {i} link {n} was not produced, or black twice (exit {r.returncode if r else '-'})"
                break
        if stopped:
            break
    done = all(links_on_disk(clips / f"shot{s['index']:02d}") >= links_needed(args.song, s["index"], s["t_end"] - s["t_start"])
               and (clips / f"shot{s['index']:02d}.mp4").exists() for s in m["shots"])
    if done:
        am = json.loads(man_path.read_text())
        for s in am["shots"]:
            i = s["index"]
            clip = clips / f"shot{i:02d}.mp4"
            if (args.song, i) in LOOP:
                looped = clips / f"shot{i:02d}_looped.mp4"
                loop_clip(clip, looped, s["t_end"] - s["t_start"])
                clip = looped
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
