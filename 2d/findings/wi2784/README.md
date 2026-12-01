# WI 2784: video-to-sprite-cycle lane

Spike record: tickets `docs/pending/2784-ah-spike-video-to-sprite-cycle-lane/spike.md` (design, results, verdict). One
stylised character on a magenta key, the Quaternius UAL1 mannequin (CC0) as the motion source, on `ai2`'s R9700.

| Folder | What it holds (committed unless noted) |
|---|---|
| `code/` | `container.sh` (the WI 1611 image, 0.34.6, arms a and c), `start_host.sh` (host 0.22.0, arm b), `a2784.py` (Qwen-Image-Edit anchors and Wan-Animate-2 graphs; refuses LoRA and pose nodes), `walk_b.py` / `run_b.sh` (arm b over `rigged-avatars/wan_action/drive.py`), `measure_anchors.py`, `reframe.py`, `follow.py`, `reach.py`, `extent.py`, `blue_share.py`, `pad.py`, `clipsheet.py`, `qcsum.py`, `do_walk.sh`, `do_c8.sh` |
| `renders/` | `control_render` reports for `walk` (81 f) and `punch` (33 f), 8 directions; the frames stay on `ai` |
| `drives/` | the driving mp4s (on `ai` only; `*.mp4` is ignored) |
| `anchors/` | the 16 Qwen-Image-Edit anchors (on `ai` only); `anchors_c/` the 8 reframed references arm (c) used (committed) |
| `walk/` | arm (b): cliptools outputs `out_s{1,2,3}/` (report, atlas, palette, profile); raw frames on `ai` |
| `animate/` | arm (c): cliptools outputs `out_c1_walk/`, `out_c8_<dir>/`; raw frames on `ai` |
| `synthetic/` | the QC control's cliptools report |
| `runs/`, `runs_failed/` | every ComfyUI run record (graph, status, seconds); the OOM'd first c0 run |
| `server/` | container and server logs, PIDs, VRAM samples, batch logs |
| `sheets/` | every sheet the verdict rests on; `blind/` and `blind_key.json` for the blind read |
