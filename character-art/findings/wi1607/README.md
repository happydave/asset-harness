# WI 1607: Z-Image Base step count, Base→Turbo handoff, weighting, Fun ControlNet on Base

Spike record: tickets `docs/pending/1607-ah-spike-zimage-steps-and-latent-handoff/spike.md` (design, results, verdict).

- `code/`: `zspike.py` (the plan: 47 stills and 5 canny extractions against a loopback ComfyUI), `sheets.py`
  (comparison sheets, 1:1 crops, blind sheets, ControlNet edge read), `start.sh` / `run_batch.sh` /
  `vram_sampler.sh` (the launch on `ai2`).
- `runs/`: one record per job: graph, prompt id, ComfyUI's execution seconds, cached nodes.
- `server/`: the ComfyUI log, PIDs with their command lines, VRAM samples, the batch log.
- `sheets/`: the sheets the verdict rests on, JPEG quality 90. `blind_key.json` decodes the `blind_*` sheets.
- `output/` (git-ignored, on `ai` only): every full-resolution still and the PNG sheets.
