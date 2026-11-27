# Findings: control passes from the robot rig, eight directions

**Date:** 2026-11-27
**Track:** rigged-avatars
**Verdict:** works (the passes). The Fun-Control acceptance run is held for a GPU claim; see Next.

## Goal

Render pose-estimator-free control inputs for video models from our own rig: an OpenPose-format skeleton, depth,
normals and a key-colour mannequin, in Clamor's eight dimetric directions (WI 2790).

## Tooling

- **Base model:** none.
- **Other software:** Blender 5.2.3 LTS (Cycles, CPU) on `ai2`; `rigged-avatars/control_render` (this commit); NumPy 2.5.1
  and Pillow 12.3.0 on `ai`.

## Licensing (commercial / redistribution)

| Artifact | License | Commercial? | Redistribute? | Source |
|----------|---------|-------------|---------------|--------|
| robot rig and walk | this repo (authored, WI 882) | yes | yes | `prototypes/blender_robot.py` |
| COCO-18 limb and colour tables | MIT (comfy-sprite-lab) | yes | yes | `control_render/vendor/comfy_sprite_lab/SOURCE.md` |
| Blender | GPL (the tool; outputs are ours) | yes | n/a | blender.org |

- **Effective output license:** this repo's.
- **Safe for a clean/commercial asset pack?** yes.

## Hardware

- **Machine / GPU:** `ai2`, CPU only: four cores (28–31) under a reeve claim.
- **Stack:** Blender 5.2.3, Cycles on the CPU with denoising off.

## Inputs

- `prototypes/out/robot.glb`, clip `walk`, `tables/robot.json`; 832×480, 16 fps, 16 frames, all eight directions.

## Steps

1. `control_render.py --rig …/robot.glb --table …/robot.json --clip walk --directions down,down_left,left,up_left,up,up_right,right,down_right --frames 16 --out OUT --pin "taskset -c 28-31"`
2. Frame 0 of the four passes per direction was cropped to the figure ([eight_directions.png](eight_directions.png)),
   and the `down` walk's mannequin and skeleton were laid out at frames 0, 2 … 14 ([down_walk_strip.png](down_walk_strip.png)).

## Result

- **Samples:** [eight_directions.png](eight_directions.png) (rows: mannequin, skeleton, depth, normal),
  [down_walk_strip.png](down_walk_strip.png), and [report_eight_directions.json](report_eight_directions.json).
- **What worked, by inspection:**
  - each skeleton lies over its mannequin's joints in all eight directions and through the walk;
  - the face points follow facing: `left` and `right` show one eye and one ear, the three-quarter back views one ear, and
    `up` both ears and no face;
  - depth shading is steady (near = white);
  - the normals read as camera-facing;
  - the mannequin's background is flat key.
- **Measured** (by `test_control_render.py --integration`):
  - every pixel 2 px or more from the figure is exactly (255, 0, 255), and `2d/cliptools` mattes it cleanly;
  - the nose pixel's depth agrees with the nose's recorded depth to within 18 of 65535;
  - the normal pass's X and Y signs agree with the depth pass's slopes in at least 97% of the sampled figure pixels, so
    +X runs right and +Y up;
  - no keypoint leaves the frame.
- **Render time:** about 5 s per direction for 16 frames, and 25 s for 81 frames, on four CPU cores.
- **What failed or surprised:**
  - The robot's head mesh is half the size `blender_robot.py`'s `box()` arguments suggest (0.13 m), and its eye boxes
    stand 0.06 m proud of the face. The first table floated the nose and ears off the head; the depth check caught it.
  - Cycles' camera space in the vector-transform node runs +Z into the scene. The normal pass sets its sign from the rule
    that seen surfaces face the camera.

## Repeatability

- Deterministic: re-running the `down` walk of step 1 (16 frames) gave the same near and far, the same keypoints, and
  pixel-identical PNGs in all four passes (Code Review, 2026-11-27). Cycles renders with one sample for depth and normals,
  and 16 for the mannequin.

## Next

- **The Fun-Control acceptance run** (`funcontrol_check.py`): the skeleton MP4 and the graph are staged and pose-free.
  The run waits on a GPU claim: reeve refuses `--gpu r9700` while ComfyUI is stopped, because its serving-tenant probe
  reads "busy unknown".
- **Tables for the `game_engine` template (WI 2794) and the first non-biped rig (WI 1587).**
