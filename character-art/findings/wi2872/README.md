# WI 2872: alibaba-pai's Base Fun ControlNet on Z-Image Base

Spike record: tickets `docs/pending/2872-ah-spike-zimage-base-fun-controlnet/spike.md` (design, results, verdict).

- `code/`: `cnspike.py` (the plan: 9 stills and 9 canny extractions against a loopback ComfyUI, built from
  WI 1607's `zspike.py`), `sheets.py` (determinism against WI 1607, the edge read against both controls, the
  sheets), `start.sh` / `run_batch.sh` / `launch.sh` / `vram_sampler.sh` / `extra_model_paths.yaml` (the launch on
  `ai2`).
- `runs/`: one record per job: graph, prompt id, ComfyUI's execution seconds, cached nodes.
- `server/`: the ComfyUI log, PIDs with their command lines, VRAM samples, the batch log.
- `sheets/`: `base_controlnet.jpg` (every cell beside its control), `crops_fire.jpg` and `crops_bar.jpg` (1:1),
  `edges.json` (the edge read).
- `output/` (git-ignored, on `ai` only): every still, canny map and control image; `output/in/` holds the two WI
  1607 stills the controls were made from.
