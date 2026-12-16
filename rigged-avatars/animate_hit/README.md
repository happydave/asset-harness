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

`findings/` holds the compose report and `.blend`, the drives' sheets and render reports, run records, measures,
every-frame and onset sheets, and the blind read with its key. Clips and raw frames stay in `work/` on `ai` (ignored).

`findings/authored/` is WI 2901's: each round's keys, report, `.blend`, sheet, and blind read with its key.
