# funcontrol_hit

WI 2850's throwaway spike: does Wan2.2 Fun-A14B-Control, driven by our own control render of a hit reaction from a
guard, give a usable hit reaction? **No, as tested** (tickets
`docs/pending/2850-ah-hit-reaction-sanctioned-model-review/spike.md`). The figure holds the guard and reacts once with
no late breakdown. But a one-frame snap into a 6–8 frame clip renders as a cut with smeared gloves, and the torso does
not follow the control.

**Correction, 2026-12-02 (tickets WI 2895):** "the torso does not follow the control" is false for `Hit_Chest` and at
most partial for `Hit_Head`. `Hit_Chest` tilts the head up and back at frames 9–11 and never doubles over, so the
clips' head-back is the control's; `Hit_Head` goes head-back at 9–10, then forward and down at 11–13
(`findings/controls/chest_mannequin_sheet.jpg`, `head_mannequin_sheet.jpg`). The cut at 9–10 stands.

| File | Does |
|---|---|
| `ual.json` | a COCO-18 keypoint table for the Quaternius UAL mannequin (CC0), for `control_render` |
| `compose.py` | a control sequence: a held pose (`Punch_Jab` frame 0, the guard) for 9 frames, then the hit clip; `--static` holds the pose throughout |
| `drive.py` | one Fun-Control clip per call: WI 2790's graph without its LoRA nodes, WI 2839's sampling, 33 f; refuses a graph with a LoRA or pose-estimator node |
| `follow.py` | the generated figure's mask against the control mannequin's, over the control's motion window, with a frozen-pose null |
| `post.sh` | on `ai`: fetch a clip from `ai2`, check frames, measure, follow, sheet |
| `nan_split.py` | WI 2871: `drive.py`'s graph with both latents saved and two decodes, a check for non-finite values and black frames |
| `nan_run.sh`, `nan_run_ai3.sh` | WI 2871: `nan_split.py` calls on `ai2`, one per fresh container behind guards, and on `ai3`, in a row in one temporary container |
| `sheet_every.py`, `blind.py` | every-frame contact sheets; coded sheets and a key for a blind read |

`drive.py` runs on `ai2` with `/opt/comfyui-env/bin/python` beside `video_fit/gen.py`. WI 2850 ran it against the host
install (`/opt/comfyui` 0.22.0, the Fun-Control pair reached through `--extra-model-paths-config`), because the `wi1611`
container gave black clips in 2 of 3 runs. WI 2871 ran the same three cells in that container with pinned memory and
async offload off and one prompt per fresh container, and had real frames in all three, one run each. The cause is
unknown; [`funcontrol_container.sh`](../../tools/comfyui-container/funcontrol_container.sh)'s header says how to start it.

`findings/` holds:
- the controls' sheets and render reports;
- run records (host and container), measures and every-frame sheets;
- GIFs of the verdict cells;
- the blind read and its key;
- the servers' logs and scripts;
- `wi2871/`: that item's run records, server logs and a sheet.

The clips and control videos are mp4s in `findings/clips/`, on `ai` only (`*.mp4` is ignored). So are WI 2871's
frames and latents, in `findings/wi2871/frames-and-latents.zip`.
