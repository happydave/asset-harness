# video_fit: generated video fitted onto our own rig (WI 2789 spike)

Throwaway spike code. The record is the tickets repo's `docs/pending/2789-ah-spike-video-fitted-motion-on-own-rig/spike.md`.

**Verdict: reference only.** A single generated view does not determine depth: two fits that match the image equally put
the hands and feet 17–55 cm apart. The fit also misses large hip flexion. Procedural keying and library retargets stay
the clean lanes.

## What is here

| File | Does |
|---|---|
| `gen.py` | ComfyUI graphs: the Z-Image-Turbo performer, the Qwen-Image-Edit-2511 side view, and Wan2.2 I2V first-last-frame clips (fp16, 20 steps, CFG 3.5, no LoRA) |
| `body.py` | MPFB 2's `game_engine` skeleton (`rig.game_engine.json`, CC0, from asset-harness `95f45ae`) with a capsule per body bone, forward kinematics, and PyTorch3D soft silhouettes per suit-colour group |
| `prep.py` | part masks from the suit's colours (HSV bands), and TAPIR point tracks (`tapir_checkpoint_panning.pt`) |
| `fit.py` | A-pose calibration from the front and side stills, then the clip fit: part masks, a chamfer coverage term, tracks, smoothness, a pose prior and a floor |
| `synth.py` | falsifiable check 1: our body playing a keyed walk, rendered in the suit's colours, and its comparison with a fit |
| `measure.py` | foot slide, jitter and loop closure in leg lengths, with two metric controls |
| `bake_joints.py` | a glb clip's bone positions per frame (Blender) for the 882/885 baselines |
| `viz.py` | overlay and front/top sheets |
| `findings/` | the sheets, clip GIFs and calibration that `spike.md` cites |

## Environment it ran in (`ai2`, 2026-11-29; removed afterwards)

- A venv over `/opt/comfyui-env`'s torch 2.10+rocm7.0, plus `iopath`, `dm-tree` and `einshape`.
- PyTorch3D at `3d749749`, built in place with HIP (`setup.py build_ext --inplace`).
- tapnet at `ceedd60b`.
- **On `ai2`'s card keep frames x tracks at or below 65,536.** `fit.py` projects the tracks with one batched product, and that card
  leaves the results past the first 65,536 unwritten, with no error
  ([findings](../../3d-static-props/findings/2026-12-19-batched-products-in-ai2-lanes.md)). The spike's 49 x 400 is 19,600.
- `body.py` imports `pytorch3d._C` before torch first uses the GPU: imported later, the HIP kernels fault on launch.
- The working folder on `ai2` was removed without copying back the run records, the input stills, the graphs or the server launch line, so WI 2834 could not replay a run exactly. A spike's close-out on `ai2` copies all of them back to `ai` first, failed runs included (the container runbook's step 7; owner, 2026-11-30).

## Licences

- PyTorch3D: BSD-3.
- tapnet and the TAPIR checkpoint: Apache-2.0; trained on Kubric MOVi-E (Google Scanned Objects CC BY 4.0, Poly Haven).
- The rig file: MPFB 2 assets, CC0.
- Generation: Z-Image-Turbo, Qwen-Image-Edit-2511 and Wan2.2, all Apache-2.0, with every loaded component read in WI 2789's
  licence round.
