# Findings: a vehicle from separate parts

**Date:** 2026-12-24
**Track:** mechanical-kit, with 3d-static-props for the generated parts
**Verdict:** works, on one vehicle with one seed a part. The generated parts are not cleared to ship (see
[Licensing](#licensing-commercial--redistribution)).

## Goal

A vehicle whose parts are separate files: wheels that turn and steer, and a cab that can come off. The test vehicle is a military
4x4, assembled and driven in Godot. It is not made for a particular game.

The short answer:

- **Script the running gear** in Blender: frame, axles, springs, wheels, bumpers. Size it to the bodies once they exist.
- **Generate each body part** from its own picture and its own mesh: cab, front end, cargo bed.
- **Draw the part pictures with an edit model** that is shown the picture of the whole vehicle.
- **Keep a fused mesh of the whole vehicle as a size guide.** Cut a part out of it only where the part meets the rest at a flat
  joint, such as a bed.

![Parts drawn by the edit model beside the same design put into words](samples-2026-12-24/part-picture-routes.jpg)

## Tooling

- **Whole-vehicle picture:** Z-Image Turbo (`z_image_turbo_bf16`, `qwen_3_4b`, `ae`).
- **Part pictures:** Qwen-Image-Edit-2511 (`qwen_image_edit_2511_bf16`, `qwen_2.5_vl_7b_fp8_scaled`, `qwen_image_vae`) with
  lightx2v's `Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16` LoRA.
- **Meshes:** the [TRELLIS.2 lane](../../3d-static-props/prototypes/trellis2-comfyui/README.md), ComfyUI v0.37.2.
- **Game parts and running gear:** Blender 5.2, headless.
- **Assembly:** Godot 4.8, `VehicleBody3D`.

The scripts, the parts and the Godot project are in the `engine-spikes` repository, in `truck/`. Its `README.md` says how to run,
check and rebuild the truck.

## Licensing (commercial / redistribution)

| Artifact | License | Commercial? | Redistribute? | Source |
|----------|---------|-------------|---------------|--------|
| Z-Image Turbo; Qwen3-4B, its text encoder | Apache-2.0 | yes | yes | [card](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo), [card](https://huggingface.co/Qwen/Qwen3-4B) |
| `ae`, the FLUX.1 autoencoder | Apache-2.0, as released with FLUX.1-schnell | yes | yes | [schnell](https://huggingface.co/black-forest-labs/FLUX.1-schnell) |
| Qwen-Image-Edit-2511; its VAE | Apache-2.0 | yes | yes | [card](https://huggingface.co/Qwen/Qwen-Image-Edit-2511) |
| Qwen2.5-VL-7B, its text encoder | Apache-2.0 | yes | yes | [card](https://huggingface.co/Qwen/Qwen2.5-VL-7B-Instruct) |
| Qwen-Image-Edit-2511-Lightning LoRA | Apache-2.0 | yes | yes | [card](https://huggingface.co/lightx2v/Qwen-Image-Edit-2511-Lightning) |
| TRELLIS.2 flow model, shape VAE, texture VAE | MIT | yes | yes | [card](https://huggingface.co/microsoft/TRELLIS.2-4B) |
| DINOv3 with the NAF upsampler, which reads the picture for TRELLIS.2 | DINOv3 License; Apache-2.0 | yes, with terms | with a copy of the licence | [lane licence findings](../../3d-static-props/findings/2026-09-23-trellis2-lane-licence.md) |
| **BiRefNet, which cuts the picture out for TRELLIS.2** | MIT, but its author says its training data has a problem | **fails our rule** | **fails our rule** | [issue #306](https://github.com/ZhengPeng7/BiRefNet/issues/306) |
| Seats and steering wheel, from this kit | our geometry, Z-Image surfaces | yes | yes | [the kit](../README.md) |
| Running gear | our geometry and procedural materials | yes | yes | `engine-spikes`, `truck/blender/build_gear.py` |

- **Effective output license:** the scripted parts and the kit's parts are clean. **The cab, front end and bed are not cleared to
  ship**, for two separate reasons:
  1. **BiRefNet.** Training data rejects a model when its maker says there is a problem, and BiRefNet's author has. The rule is of
     2026-12-24, later than the lane's own records, which listed BiRefNet as plain MIT until 2026-12-25 (WI 3625). The way out is to
     cut the picture out by a key colour, as the lane does since that day
     ([findings](../../2d/findings/2026-12-25-key-colour-cutouts.md)), and make the meshes again. These have not been.
  2. **DINOv3's provenance is an open question** (O1 in the [lane licence findings](../../3d-static-props/findings/2026-09-23-trellis2-lane-licence.md#owner-decisions)):
     the file came through a mirror that tags it MIT. Each mesh's licence record says `conditional` until that is decided.
     Deciding it does not clear these three meshes, because of BiRefNet.
- **Training data:** no maker in the picture steps lists its sources. Those files, TRELLIS.2, DINOv3, NAF and BiRefNet are in the
  training-data register, `docs/projects/asset-harness/training-data-register.md` in the tickets repository.
- **Safe for a clean/commercial asset pack?** Prototype only, while the generated parts are in it.
- **Notes:** crediting "Built with DINOv3" is recommended, not required. The words are in Meta's web page and not in its licence
  file, and we read a generated mesh as an output, which does not trigger the duty. Whether to show it is open (O2, same findings).

## Hardware

- **Machine / GPU:** `gtr` (gfx1151, Strix Halo) for the pictures and meshes; the workstation for Blender and Godot.
- **Stack:** the lane's ROCm container for the meshes; `gtr`'s ComfyUI service for the pictures.

## Inputs

- **Whole vehicle:** seed 11, 8 steps, cfg 1.0, res_multistep / simple, shift 3.0, 1344×768.
- **Part pictures:** seed 11 of 11 and 12, 4 steps, cfg 1.0, euler / simple, shift 3.1, 1024×1024, 20 to 70 s each.
- **Prompts:** the whole vehicle's and the three parts', as run, are in [`prompts.json`](samples-2026-12-24/prompts.json).
- **Meshes:** one run a part, 700,000 faces asked for; 851, 440 and 480 s for the cab, front end and bed.

How to word a prompt for a part is not settled here; WI 3480 is to test it.

## Steps

1. **Draw the whole vehicle.** Use the picture for its look and as the source for steps 2 and 3. Do not copy its mechanics: shafts,
   springs and gearboxes came out wrong in the pictures. Do not collect side, front and rear views to work from either: each
   separately drawn view, and each view on one turnaround sheet, was a different vehicle.
2. **Make one fused mesh of it, as the size guide.** Scale it by the wheel, here to a radius of 0.45 m, which makes it 4.3 m long.
3. **Draw each body part.** Give the edit model the whole-vehicle picture and ask for one part of it. It drew a cab, front end and
   bed of one design at both seeds. The same design put into words for Z-Image gave different vehicles.
4. **Make one mesh from each part picture.**
5. **Turn each mesh into a game part.** `build_body.py` does this in order:
   1. Cut out the windows, found by their pale colour. The meshes have solid panes there, and flat clear ones replace them.
   2. Bring the paint to one colour. The three meshes had three shades of one green, the front end's several times darker.
   3. Keep one half, to be mirrored at the end. Anything on one side only is lost or doubled.
   4. Thin it to about 60,000 triangles, and then delete the faces that no ray from outside can reach.
   5. Reduce what is left to the part's budget, and bake colour, roughness and normals from the dense mesh. The budgets are in
      `body.json`: 5,000, 4,000 and 3,000 triangles for the cab, front end and bed.
6. **Script the running gear to suit the bodies.** Start from the guide's sizes and change them once the bodies are in place.
7. **Assemble from separate files,** each with a mounting point: its place on the truck, in `godot/truck.json`.

![Picture, mesh and game part for the cab, front end and cargo bed](samples-2026-12-24/picture-to-part.jpg)

Row 1 shows the cab and front end from the front, and rows 2 and 3 show them from behind.

Step 5.4 is the one that is easy to miss. Of the thinned halves, 45 % of the cab's faces, 71 % of the front end's and 49 % of the
bed's were hidden. WI 3569 records 62 % for the fused truck, which tore badly at 24,000 triangles with those faces left in and came
out clean without them.

## Result

| Part | Source | Triangles | Fitted by hand |
|------|--------|-----------|----------------|
| Cab | picture and mesh | 4,362 | position, three boxes, the shade that counts as glass |
| Front end | picture and mesh | 3,792 | position |
| Cargo bed | picture and mesh | 2,924 | position, one box |
| Running gear and other scripted parts | Blender script | 23,352, the four wheels 14,336 of them | sizes, to suit the bodies |
| Two seats, steering wheel | this kit | 1,488 | position, turn, scale |

The truck is 35,918 triangles in 37 placed parts from 21 files.

![The truck from parts, whole and apart, beside the fused mesh](samples-2026-12-24/parts-and-fused.jpg)

The fused mesh is the one reduced to 22,296 triangles. The truck is shown before a narrow slot under its windscreen was closed.

**What worked:**

- **It reads as mostly one vehicle.** Two fresh readers, one a round, compared unnamed pictures of it and of the fused mesh reduced
  to 22,296 triangles. Both preferred the parts truck, 6.5 against 5 and then 7 against 4.5 out of 10. The triangle counts were not
  equal, and most of the difference is wheels and running gear.
- **It drives.** The wheels roll the distance covered, the front ones steer, and it stays up over a kerb. The test passes its 14
  checks, and seven of them fail when nothing touches the controls, as they should.
- **The parts met each other.** The bonnet's top reached the bottom of the windscreen frame with nothing stretched.

**What failed / artifacts:**

- **The first round failed its own test.** The reader named pieces that looked foreign: a square box before the windscreen, plain
  bumper and steps, a tall cab against a low nose. Those were reworked once. The second reader still saw "some
  assembled-from-parts signs", and found the fused mesh the more unified of the two.
- **The bodies do not keep the guide's proportions.** Each was compared with its box on the guide, and failed if its axes would
  need stretching more than 15 % differently. That limit was a guess. The bed passed at 14 %. The cab was
  1.40 m deep against 1.09 m, and the front end 0.72 m high against 0.92 m. The chassis was lengthened to suit, from a wheelbase of
  2.44 m to 3.02 m. A chassis fixed beforehand would not have fitted.
- **Cut edges are ragged** at the cab's lower rear and under the bed. Neither shows on the assembled truck.
- **Parts cut from the fused mesh** were mixed. The bed came out nearly clean. The cab and front end tore where they had been joined.
  A wheel was less round and much coarser than one made from its own picture, and open at the back.

## Repeatability

- **Not shown:** how often a part comes out usable, and whether a second vehicle can share these parts. This is one vehicle, with one
  seed used for each part.
- The mesh lane does not give the same bytes twice, so a rerun gives a similar part and not this one.
- Each generated part needed its position set by hand, and two of the three needed boxes typed in for recesses and scraps.

## Next

- WI 3570: the mesh-to-part step as a tool in this repository.
- WI 3480: how to ask Z-Image for a single object by itself, with no vehicle to match.
- WI 3621: the cab, front end and bed scripted too, to compare the two sets.
- WI 3622, done: [a slight curve for flat body panels](2026-12-25-curved-panels.md).

The full records are WI 3477 (pictures and fused meshes) and WI 3569 (the truck) in the tickets repository.
