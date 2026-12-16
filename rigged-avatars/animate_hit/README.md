# animate_hit

WI 2877's throwaway spike: does Wan-Animate-2 (bf16 distill, no LoRA), driven by our UAL1 mannequin render, give a
usable hit reaction entered from the guard, and does spreading the guard's drop over 3+ Wan latents remove the cut
(tickets `docs/pending/2877-ah-spike-funcontrol-hit-reaction-12f-blend/spike.md`)?

| File | Does |
|---|---|
| `compose_hits.py` | Blender: one `.blend` of drive actions from UAL1's `Punch_Jab` guard and `Hit_Chest` / `Hit_Head`: `static`, `snap_*`, `x1b4_*`, `x3b4_*`, `x3b12_*` (speed ×1 or ×3, cross-fade of 0, 4 or 12 frames) |
| `cells.py` | the clip list over WI 2784's `a2784.animate` graph, unchanged; refuses LoRA and pose nodes |
| `container.sh`, `run.sh`, `extra_models.yaml` | the `wi2877` container (WI 1611 image, 0.34.6) on `ai2`, and a detached batch runner |
| `hit_measure.py` | follow against the drive with a frozen null, top-of-figure direction, the per-frame step, real frames |
| `strip.py` | onset strips of a clip |
| `probe_clips.py` | Blender: head and hand positions per clip of a library, to find one that starts in a guard |
| `author_hit.py`, `author.sh` | Blender: one hit keyed from the guard out of `findings/authored/<round>/keys.json`, rendered on WI 2877's camera with its every-frame sheet |
| `measure_drive.py` | fists forward of the guard, largest fist step and head recoil, against `x3b12_chest` |
| `cells_auth.py` | WI 2901's clips over the same graph, on ComfyUI 0.46.3: submit, or `--collect` a finished prompt |
| `gtr_start.sh`, `gtr_watch.sh`, `gtr_clip.sh` | `gtr`: the spike's own container on 7124 beside the standing service, its memory watchdog, one clip per call |
| `fetch_clip.sh`, `clip_iou.py` | copy a clip from `gtr`, check it by sha256 and measure it; silhouette overlap of two clips |
| `blind_set.py` | coded sheets and key for a blind read |
| `hurt_sprite/` | WI 3196: picked frames of WI 2901's clips as a 128 px held-frame sprite (`picks.json`, `build.py` over cliptools `run`), its coded sheets (`sprite_sheets.py`), both blind reads with their keys, and the last pick of each seed in `sprites/` |

`findings/` holds the compose report and `.blend`, the drives' sheets and render reports, run records, measures,
every-frame and onset sheets, and the blind read with its key. Clips and raw frames stay in `work/` on `ai` (ignored).

`findings/authored/` is WI 2901's: each round's keys, report, `.blend`, sheet, and blind read with its key.
`findings/gtr/` is its GPU half: run records, server logs, measures, the coded sheets, and the blind read
(`blind_read.md`). Verdict: the authored drive gives a hit that reads as one, but frames 13 and 14 are smeared in both
seeds, so the clips are not usable whole (tickets `docs/pending/2901-ah-spike-hit-reaction-authored-from-guard/spike.md`).

A blind reader can swap two codes: ask for one identifying detail per clip, and check the answers against the key by
content.

`hurt_sprite/` verdict: frames 10, 12, 16, 20, 24 and 32 read as a hit from the front in both seeds, but neither passed:
the recoil cell's hands break up at 128 px, and seed 2's plume is cut by the canvas (tickets
`docs/pending/3196-ah-spike-hurt-sprite-from-clean-frames/spike.md`). Seed 1 needs `--merge 0.03`, or its shield gets a
tan patch that changes from cell to cell.

```
2d/cliptools/.venv/bin/python rigged-avatars/animate_hit/hurt_sprite/build.py WORK OUT s1_pick2 s2_pick2
```
