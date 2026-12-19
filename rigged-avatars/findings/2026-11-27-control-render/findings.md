# Findings: control passes from the robot rig, eight directions

**Date:** 2026-11-27
**Track:** rigged-avatars
**Verdict:** works: the passes, and the skeleton steering Wan2.2 Fun-Control with no pose estimator in the graph.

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
    (Since 2026-12-19 the script's arguments are the sizes built; the mesh is the same.)
  - Cycles' camera space in the vector-transform node runs +Z into the scene. The normal pass sets its sign from the rule
    that seen surfaces face the camera.

## Repeatability

- Deterministic: re-running the `down` walk of step 1 (16 frames) gave the same near and far, the same keypoints, and
  pixel-identical PNGs in all four passes (re-run 2026-11-27). Cycles renders with one sample for depth and normals,
  and 16 for the mannequin.

## Fun-Control acceptance (2026-11-27)

- **Run:**
  - the `down` walk at 832×480, 81 frames, 16 fps;
  - the skeleton encoded to MP4 on `ai` (`funcontrol_check.py prepare`);
  - WI 2579's ephemeral ComfyUI 0.34.6 container on the R9700, under reeve claim `wi-2790-20261127-1627`;
  - the Wan2.2-Fun-A14B-Control fp8 pair with the i2v lightx2v 4-step LoRAs: 4 steps split 2/2, cfg 1, shift 5, euler,
    seed 2790;
  - the mannequin still as `ref_image`.
  - The prompt executed in 142.6 s.
- **The graph sent** ([funcontrol_graph.json](funcontrol_graph.json)) holds 13 node classes, none of them a pose
  estimator or preprocessor (checked by `funcontrol_check.pose_free`).
- **Reading** ([funcontrol_compare.png](funcontrol_compare.png); columns: our mannequin, our skeleton, Fun-Control's
  output; rows: frames 0, 20, 40, 60). The generated robot follows the skeleton's phase in all four frames:
  - at frame 0 the screen-right leg is raised and the screen-left straight, as in the skeleton;
  - at frames 20 and 60 the legs pass;
  - at frame 40 the screen-left leg is raised.
  - Supported: four frames of one run and one seed. The body-only COCO-18 skeleton steers the model with no hand or face
    points.
- **The generated background drifts pinker** (corner (251, 19, 248) against the key (255, 0, 255)): the VAE colour
  shift that `2d/cliptools`' hue keying tolerates.
- **Cleanup:** the container and the run's `wi2790/` files on `ai2` were removed afterwards, and the ledger records the
  run.

## Next

- **Tables for the `game_engine` template (WI 2794) and the first non-biped rig (WI 1587).**
- **WI 2784:** the skeleton or the depth pass as Fun-Control's control video, the mannequin for Wan-Animate-2.
