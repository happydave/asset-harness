# wan_action

Throwaway code and findings of tickets WI 2839 (spike): Wan2.2 I2V action and locomotion prompts on `ai2`, fp8_scaled,
no LoRA. The verdict and every measured number are in the work item's `spike.md`; this folder holds what it rests on.

| File | What it does |
|---|---|
| `drive.py` | One clip per call: each cell (A0–A2, B1–B4 walk and run, C1–C4) is a named edit of `../video_fit/gen.py`'s `wan_flf` graph, imported unchanged. `--steps 40` gives set D |
| `stills.py` | Z-Image Turbo posed stills (fight, guard): WI 2789's performer prompt with the pose changed |
| `measure.py` | Stride, foot lift (the suit's white shoes, tracked), centring drift, ground change and key drift from a folder of frames on green |
| `controls.py` | A block figure on green with a set stride, lift and drift: the measure's known-motion control |
| `sheets.py` | A contact sheet of every third frame (`--every`), a GIF, an mp4 |
| `short_strike.py` | WI 2851: one clip from WI 2839's recorded graph for a cell and seed, only its length changed |
| `strikes.py` | WI 2851: a strike counter (failed its baseline check; its counts are not used), the move's extent and the return to stance |

`findings/`:
- `clips/`: every clip as an mp4 (H.264, crf 23, 16 fps, all frames);
- `sheets/`: every clip's contact sheet, and set D's 20 against 40 steps;
- `measures/`, `runs/`: each clip's measures and frame check, its ComfyUI graph and status (`*.run.json`) and cell
  (`*.cell.json`);
- `inputs/`: the start stills, and a sheet of all eight Z-Image seeds;
- `controls/`, `blind/`, `server/`: the measure controls, the blind read's sheets and key, the server's launch
  script, log, PIDs and VRAM samples.

Measures need `../../2d/cliptools/.venv` (NumPy, SciPy, Pillow). A clip needs an ephemeral ComfyUI on `ai2` under a
reeve claim, reached by an ssh tunnel on port 7124 (`findings/server/start.sh`).

`findings/wi2851/` holds tickets WI 2851's (33 and 49 frame strikes): run records, measures, sheets of every second frame
and three GIFs, the blind read's sheets of every frame and key, and the server's launch script, logs and VRAM samples.
Its mp4s in `findings/wi2851/clips/` stay on `ai`, out of git.
