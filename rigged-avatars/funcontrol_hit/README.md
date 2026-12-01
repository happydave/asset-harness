# funcontrol_hit

WI 2850's throwaway spike: does Wan2.2 Fun-A14B-Control, driven by our own control render of a hit reaction from a
guard, give a usable hit reaction? **No, as tested** (tickets
`docs/pending/2850-ah-hit-reaction-sanctioned-model-review/spike.md`). The figure holds the guard and reacts once with
no late breakdown. But a one-frame snap into a 6–8 frame clip renders as a cut with smeared gloves, and the torso does
not follow the control.

| File | Does |
|---|---|
| `ual.json` | a COCO-18 keypoint table for the Quaternius UAL mannequin (CC0), for `control_render` |
| `compose.py` | a control sequence: a held pose (`Punch_Jab` frame 0, the guard) for 9 frames, then the hit clip; `--static` holds the pose throughout |
| `drive.py` | one Fun-Control clip per call: WI 2790's graph without its LoRA nodes, WI 2839's sampling, 33 f; refuses a graph with a LoRA or pose-estimator node |
| `follow.py` | the generated figure's mask against the control mannequin's, over the control's motion window, with a frozen-pose null |
| `post.sh` | on `ai`: fetch a clip from `ai2`, check frames, measure, follow, sheet |
| `sheet_every.py`, `blind.py` | every-frame contact sheets; coded sheets and a key for a blind read |

`drive.py` runs on `ai2` with `/opt/comfyui-env/bin/python` beside `video_fit/gen.py`. Run it against the host install
(`/opt/comfyui` 0.22.0, the Fun-Control pair reached through `--extra-model-paths-config`), not the `wi1611` container:
fp8 without a LoRA gave black clips there in 2 of 3 runs (WI 2871).

`findings/` holds:
- the controls' sheets and render reports;
- run records (host and container), measures and every-frame sheets;
- GIFs of the verdict cells;
- the blind read and its key;
- the servers' logs and scripts.

The clips and control videos are mp4s in `findings/clips/`, on `ai` only (`*.mp4` is ignored).
