# WI 2882: one character design across 8 direction anchors

Spike record: tickets `docs/pending/2882-ah-spike-consistent-direction-anchors/spike.md`. Verdict: neither route gives
one design across the 8 directions. Route (1), Qwen-Image-Edit-2511 with WI 2784's `A_left_s2` as a second picture,
copies the reference's side view. Route (2), the same edit from a figure coloured by part, keeps the views and loses the
design. 8-direction sets stay with the 3D bake.

| Folder | What it holds |
|---|---|
| `code/` | `a2882.py` (the two-picture edit over WI 2784's `a2784.py`), `container.sh`, `run_guarded.sh` (WI 2900's guards), `colour_still.py` (route (2)'s inputs), `pose_check.py`, `bands.py`, `setsheet.py` |
| `anchors/` | the 32 edits, `R<route>_<dir>_s<seed>/` |
| `inputs_r2/` | route (2)'s coloured stills |
| `sets/` | WI 2784's two sets and the constructed control (a mirrored `left` as `right`) |
| `sheets/` | set sheets, pose and band measures |
| `blind/`, `blind_key.json` | the coded sets the blind reader scored, and the key |
| `runs/`, `server/` | ComfyUI run records; container, launch, batch and VRAM logs |
