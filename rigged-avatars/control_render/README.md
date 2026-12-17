# control_render

Renders control passes from our own rigs: no pose estimator, licence-clean. For a rigged character, a clip and camera
directions, it writes four passes per frame plus a posed still:

| Pass | Encoding |
|---|---|
| `skeleton` | OpenPose-format COCO-18 skeleton on black, drawn from the rig's bones (limbs at colour × 0.6, width `max(2, round(H/80))`, then joint discs) |
| `depth` | 16-bit grey, near = white, one range per clip and direction (never per frame); background 0 |
| `normal` | camera-space normals, +X right, +Y up, +Z toward the camera, encoded `(n + 1) / 2 × 255`; background 0 |
| `mannequin` | the rig's meshes in neutral grey, on an exact key colour (magenta or green, as `2d/cliptools` keys) |

They feed Wan2.2 Fun-Control and VACE-Fun (control videos), Wan-Animate-2 (the mannequin as driving video), WI 2784's
direction anchors and posed starts, and WI 973's baker, which reuses `cameras.py`.

## One command (on `ai`, rendering on `ai2`)

```
reeve reserve ai2 --wi <WI> --for 1h --cores 28-31 --note "control renders"
rigged-avatars/control_render/.venv/bin/python rigged-avatars/control_render/control_render.py \
    --rig rigged-avatars/prototypes/out/robot.glb --table rigged-avatars/control_render/tables/robot.json \
    --clip walk --directions down,left,up --frames 81 --fps 16 --out OUT --pin "taskset -c 28-31"
reeve release ai2 --wi <WI>
```

- **What it does:** it copies the Blender script, its modules, the rig and the table to a fresh `mktemp -d` folder on
  `ai2`, runs Blender 5.2.3 there under `--pin`, copies `OUT/` back and removes the remote folder.
- **What it refuses, before any remote work:**
  - unknown directions;
  - sizes that are not multiples of 16;
  - a GLB clip name it lacks, with the clip names it has;
  - an `--out` that is, is inside, or contains the rig's or the table's folder (for a symlinked file, its target's folder
    too).
- **What it refuses on `ai2`, before rendering:** a clip a `.blend` rig lacks, a still frame outside the clip, and a table
  that does not fit the rig (a missing bone, or an armature it cannot pick).
- **Output:** `OUT/<direction>/{skeleton,depth,normal,mannequin}/f_NNNN.png`, `keypoints.json` (per frame: pixel x and y
  with y downward, camera-space depth, `visible`), `still/` (`--still-frame N`, default the clip's start) and
  `OUT/report.json` (camera, framing, depth range, out-of-frame counts, render seconds).
- **Directions:** `down` (faces the viewer), `down_left`, `left` (faces screen-left), `up_left`, `up` (back to the
  viewer), `up_right`, `right`, `down_right`. They are orthographic, 30° above the horizon (Clamor's 2:1 dimetric), and one
  framing serves every direction of a character. `--projection persp --focal MM` gives a perspective camera instead.
- **Loops:** give a looping clip an `--fps` that makes its loop a whole number of frames. `Walk_Loop` (32 frames at
  24 fps) is 16 frames at `--fps 12` and 32 at `24`; at `16` it is 21.33 and repeats exactly only every 64.
- **Engine:** `--engine cycles` (the default) renders on the CPU, so a cores-only reeve claim is enough: 81 frames at
  832×480 take about 25 s on four cores. `--engine eevee` uses the GPU, and needs `--gpu r9700` in the claim.

## Keypoint tables (`tables/<rig>.json`)

- **What a point is:** a bone (its **head** is the anchor; glTF import does not keep authored bone tails) plus an offset
  in rest armature space. Face points also carry a `facing` vector and a `min_dot`. A face point is hidden when
  `dot(posed facing, to_camera) ≤ min_dot`, so back and three-quarter views drop the face points they cannot see.
- **`coco18` tables** hold the 18 COCO points by name and in order, and take their limbs and colours from comfy-sprite-lab's
  tables (`vendor/comfy_sprite_lab/`, MIT).
- **`custom` tables** (a non-biped rig) name their own `limbs` and give `max(limbs, points)` `colours`.
- **`armature`** (optional) names the armature to use. A rig with several needs it, and a named armature the rig lacks
  is refused.
- **`forward`, `up` and `right`** are the rig's anatomical axes. **Map points by anatomy, never by bone suffix:** the
  robot faces +Y, so its `.L` bones (at +X) are its anatomical right.

`tables/robot.json` is the robot of WI 882 (`prototypes/out/robot.glb`, clips `walk` and `idle`). Its head mesh is
0.13 m across, half what `blender_robot.py`'s `box()` arguments suggest, so the nose and ears sit on the faces measured
on the imported GLB.

## Fun-Control acceptance

`funcontrol_check.py` encodes the skeleton sequence (`prepare`, ffmpeg on `ai`) and builds WI 2579's two-stage
Fun-Control graph with our skeleton as `control_video` and the mannequin still as `ref_image`. It checks that the
graph holds no pose-estimator node, and runs it against a ComfyUI server (`run`). The run needs the R9700 under a reeve
claim and WI 2579's container, by the ops persona's playbooks. Start that container with
[`tools/comfyui-container/funcontrol_container.sh`](../../tools/comfyui-container/funcontrol_container.sh): from `ai`,
`rsync -a tools/comfyui-container/ notdave@ai2:wi2579/comfyui-container/`, then `~/wi2579/launch.sh` on `ai2`, a wrapper
that runs that copy. It removes the old container if it has exited, and refuses, saying how to take it down, if it still
runs. Then it removes a dead container's empty database lock, runs a GPU probe, and starts the container only if the
probe passes.

It was run on 2026-11-27 (`findings/2026-11-27-control-render/`): the robot's `down` walk steers Fun-Control, and the
generated legs follow the skeleton's phase.

## Tests

```
python3 -m venv rigged-avatars/control_render/.venv && rigged-avatars/control_render/.venv/bin/pip install -r rigged-avatars/control_render/requirements.txt
rigged-avatars/control_render/.venv/bin/python -B rigged-avatars/control_render/test_control_render.py                    # unit, no Blender
rigged-avatars/control_render/.venv/bin/python -B rigged-avatars/control_render/test_control_render.py --integration --pin "taskset -c 28-31"
```

The integration checks render the robot on `ai2` (about 75 s) and need a reeve claim there. They also run
`2d/cliptools`' matte on the mannequin pass, so that tool's venv must exist.
