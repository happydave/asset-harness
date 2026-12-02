---
name: prompting-wan-i2v
description: Use when writing a motion prompt or picking a config for a Wan2.2 image-to-video (i2v-A14B) clip in ComfyUI — animating a still into a short shot on ai2.
---

# Prompting Wan2.2 i2v

## Overview

Wan2.2 i2v-A14B is a two-stage mixture-of-experts model: a high-noise expert carries structure and
motion, a low-noise expert carries detail. The still is frame 0, so the prompt describes what *changes*.
**Both experts are required** — one alone wanders (pop-ins, morphing, night drifting to day).

## Recipe — take it whole

`generate_clip.py` builds this with no flags except the frame count: its default is still 33, so a
shot with motion passes `--frames 81`. The 4-step LoRAs belong to the 4-step 2/2 split; mixing
settings between recipes is how earlier runs failed. **Licence lane:** no LoRA, so use `--no-lora`
(Alternatives).

| Setting | Value |
|---|---|
| Stages | both — high-noise steps 0→2, low-noise 2→4 |
| Checkpoints | `wan2.2_i2v_high/low_noise_14B_fp8_scaled` |
| LoRA | both `lightx2v_4steps` LoRAs, one per stage |
| Steps / cfg | 4 / 1 |
| Sampler / scheduler / shift | euler / simple / 5 |
| Resolution / frames | 1280×720 @ 16 fps: **81 f (≈5 s) for any shot with motion** — Wan 2.2 is trained and shipped at 81 f; 33 f (≈2 s) only for a micro-accent (a blink, a flicker) |
| Cost | 33 f ~127 s; 97 f 791 s (both measured on `ai2`); 81 f not measured — budget ~10 min, not the 2.5× a linear guess gives |
| If framey | `interpolate.py --fps 48` on the finished mp4 |

```bash
python3 generate_clip.py --server http://127.0.0.1:7124 --image still.png --out clip_name --seed 301 \
  --prompt "<scene + one gentle motion — see Writing the prompt>"
# licence lane (no LoRA); a figure's walk or run takes the flags in Motion on the licence lane
python3 generate_clip.py --server http://127.0.0.1:7124 --no-lora --frames 81 --image still.png --out clip_name \
  --seed 301 --prompt "..."
```

`--server` names where the job runs, not a recipe setting. Without it the scripts go to `http://ai2:8188`, the
shared `comfyui.service`, which is disabled. Run your own on `ai2`:

1. **Claim** the GPU, cores and port from `ai` (reeve is the estate's reservation tool; `reeve --help`):
   `reeve reserve --wi <WI> --for 3h --gpu r9700 --cores 24-31 --port 7124 --note "wan clips" ai2`. `not-yet`: add
   `--wait 2h`; `refused`: ask for other cores or another port. Never start the server without a claim. Another
   claim's cores or port replace 24-31 and 7124 in `taskset`, `--port`, the tunnel and `--server`.
2. **Launch** over `ssh ai2` the ComfyUI line (`setsid taskset … main.py …`, run from `/opt/comfyui`) of
   `../../rigged-avatars/wan_action/findings/server/start.sh`, with its `$d` a folder of your own on `ai2` (create
   `input`, `output`, `user`, `temp` and `logs` in it) and a log name of your own for `$tag`. Do not run the
   script: it writes to another item's `~/wi2839` and starts a VRAM sampler. Record the server's PID.
3. **Tunnel** from `ai`, to a local port `ss -ltn` shows free (it is the port in `--server`):
   `ssh -N -L 7124:127.0.0.1:7124 ai2` (record its PID); once the server's log shows it listening,
   `curl -s http://127.0.0.1:7124/system_stats` answers.
4. **Afterwards:** stop the server by its recorded PID, close the tunnel, `reeve release --wi <WI> ai2`.

### Before a batch

- The ComfyUI the job runs on needs `--disable-mmap` (a checkpoint load is 6 s with it, 36 min without).
  Your own server: it is in your launch line (`start.sh`'s has it). The shared `comfyui.service`, only if
  you use it: `ssh ai2 'systemctl show comfyui.service -p ExecStart | grep -o -- --disable-mmap'`; report
  a missing flag, do not change the config.
- Wan clips back to back on one server need no restart. Restart before any ACE-Step or Z-Image batch
  that follows Wan jobs: they leave the model manager evicting every job. Your own: stop it by its
  recorded PID and start it again; the shared service is the owner's to restart.

### Longer shots

`chain_clip.py` chains links (generate → clean the last frame → generate from it → concat), measures
every seam, and resumes. It builds the 4-step LoRA recipe only, so it is not a licence-lane tool. Its
`--disable-mmap` check reads `comfyui.service` on `--server`'s host: through a tunnel that is the local
host, not `ai2`, so check your own launch line instead. 720p × 97 f works; 832×480 is the cheaper default.
The per-seam cleanup compounds, so it stays near identity: **no sharpen, no colour grade, no img2img or
realifier** on a seam frame. Gates: continuity (SSIM within 0.05 of the local norm) and acuity (±10%).

The gates were calibrated on 97-frame links, not on the 33-frame single clip, so moving single clips
to 81 f leaves them as they are. Each gate compares a seam with the 8 frames before it, not with the
link length. What link length does change is the seam count: 81-frame links put 20% more seams in a
minute than 97-frame links, and each seam is one more cleanup pass, which is the part that compounds.
Keep links at 97 f unless a measurement says otherwise.

## Alternatives

- **`--fp16`** — precision-sensitive shots only (a close subject where softness would read). 3×
  slower on the 4-step recipe, spills to lowvram, ~69 GB host RAM.
- **`--no-lora`** — the licence lane's recipe: no LoRA at all (the 4-step recipe and the three-sampler
  split both load one). The flag sets 20 steps (split 10/10) and cfg 3.5; everything else is the recipe's. Negatives
  act on every step. Measured on `ai2` at 832×480 or 480×832: 17 f ~2 min, 33 f ~4 min, 49 f ~7 min, 81 f ~16 min, peak VRAM
  ~21 GiB; 1280×720 not measured. For body motion, see Motion on the licence lane.
  ```bash
  python3 generate_clip.py --server http://127.0.0.1:7124 --no-lora --width 832 --height 480 --frames 49 --image still.png --out clip_name --seed 302 --prompt "..."
  ```
  A black clip ("invalid value encountered in cast") has been seen on `ai2` with this pair and no LoRA,
  and did not come back in a replay; its cause is not known. Re-run once and look at the frames;
  report a second black run.
- **Wan-Animate-2 (motion from our own render, licence lane)** — a reference image (the character) plus a driving video
  (raw frames of our Blender mannequin; no pose extractor). It needs the 0.34.6 container (the WI 1611 image), not the
  host's 0.22.0. Run `wan_animate_2_distill_bf16` with the Comfy distilled template's settings, without its LoRA: 10 steps,
  `lcm`, simple, cfg 1, shift 5, `WanAnimate2Cache` on the CPU, one 81-frame fragment. Launch with `--reserve-vram 8`:
  without it ComfyUI loads 28.6 GB of the model and runs out of memory at the first step. At 480×832 on `ai2`: 81 f
  ~7 min, 33 f ~2 min. Frame the reference like the drive (same height and foot line); the background follows the
  prompt ("a flat, uniform magenta background"). It followed walks in 8 directions and a one-shot punch on one
  character (WI 2784): legs track the drive's phase, a punch's reach peaks within 2 frames of the drive's. It holds
  the reference less closely than the i2v walk does (a darker tunic, a shield turned edge-on, more absent colour), and
  it leaves key-tinted smears by fast limbs. A punch foreshortened by the camera stays hard to read. Render a loop's drive at a frame rate that makes the loop a whole number of frames.
- **A camera variant** — `Wan2.2-Fun-A14B-Control-Camera` takes pan/zoom/rotate/static codes through
  `WanCameraEmbedding`, independent of the prompt, and works with the 4-step LoRA. Reported weak on
  illustration-style input; not run here.

## Writing the prompt

- **On this recipe**, gentle motion verbs ("mist churning", "figures slowly stumbling"), not camera
  moves. That is a property of the recipe, not of Wan 2.2: the 4-step LoRA on the high-noise expert
  (the stage that carries global motion) suppresses motion, and 33 f is too short for a move to read.
  Wan 2.2 does take camera direction, seed-dependently. For a camera move use 81 f and the
  three-sampler split, a camera variant (Alternatives), or a depth-driven pass that invents nothing.
- Phrase a camera move as its **destination**, last in the prompt: "pans left to the fireplace", not
  "pans left". Wan guides and Lightricks' camera-LoRA cards converge on this.
- One primary motion per shot. Anchor what stays still ("face still, only the hair moves"). ~80–120
  words; describe what changes, not the scene already in the image.
- Start image is opaque RGB. Alpha makes Wan invent a background and hallucinate title text.
- A clip is an accent: most shots are Ken Burns stills. Never place a clip next to its own source still.

## Motion on the licence lane

A figure's motion on the `--no-lora` recipe, side-on, on a key colour:

- **Set-up:** `--no-lora --frames 81 --high-steps 8 --width 480 --height 832`: the stock negative, first frame
  only, the high-noise expert on steps 0–7 of 20 (Wan's 0.9 boundary; the default splits 10/10); ~16 min per clip.
  49 f pinned to the start still gives a march in place; 40 steps added nothing over 20 in the two cells tried.
- **Walk:** "walks on the spot …" or "walks to the left … the camera tracks alongside, keeping the person centred"
  both give a walk in place. Pinning the last frame to a mid-stride start (`--last-image` the same still) still
  walks, and closes on the start pose. Pinned or not, cut a loop by its period.
- **Run:** write it travelling with the tracking camera; "runs on the spot" gives a walk. Never pin a run.
- **Attack:** start from a posed stance, with the Set-up's flags and the length below.
  - **Kick:** `--frames 33` gives one full-height kick (2 of 2 seeds, ~4 min a clip); 49 f and 81 f repeat it. The leg
    smears, the arms swap sides and the figure drifts.
  - **Punch:** it repeats about every 4–5 frames from its first onset at every length tried (33, 49, 81 f), whatever
    the beat count, so cut one beat from a 33 f clip.
  - Count a repeated move from every frame: a sheet of every second or third frame misses most retractions.
- **Hit reaction:** not usable; it breaks down after ~15 frames. Use a motion source.
  - Fun-A14B-Control driven by a control render of a CC0 hit clip from a guard is not usable either (WI 2850). It
    reacts once at the control's moment, with no breakdown later. But a one-frame snap into a 6–8 frame clip comes out
    as a cut with smeared gloves, and the torso does not follow the control.
    - **Correction, 2026-12-02 (WI 2895):** "the torso does not follow" is false for `Hit_Chest` and at most partial
      for `Hit_Head`. `Hit_Chest` tilts the head up and back and never doubles over, so the clips' head-back is the
      control's (`rigged-avatars/funcontrol_hit/findings/controls/chest_mannequin_sheet.jpg`,
      `head_mannequin_sheet.jpg`). The cut stands.
  - Run LoRA-free Fun-Control on the host install: the `wi1611` container gave black clips in 2 of 3 (WI 2871).

```bash
python3 generate_clip.py --server http://127.0.0.1:7124 --no-lora --frames 81 --high-steps 8 --width 480 --height 832 \
  --image midstride.png --out run_s1 --seed 1 --prompt "The person runs fast to the left, both feet leaving the ground \
on each stride, arms pumping. The camera tracks alongside at the same speed, keeping the person centred in frame and \
full body visible. Side view, plain flat green background, even lighting."
```

A walk takes the same flags (and may add `--last-image midstride.png`) with: "The person walks steadily to the left
with long natural strides, heels striking the ground and arms swinging in opposition to the legs. The camera tracks
alongside at the same speed, keeping the person centred in frame and full body visible. Side view, plain flat green
background, even lighting."

## Negatives

Keep the stock negative in `generate_clip.py` verbatim. At cfg 1 negatives are inert: the 4-step
recipe runs every step at cfg 1. `--no-lora` runs at cfg 3.5, where they act.

The **three-sampler split** makes them live for a few tens of seconds, not an hour: high-noise with
*no* speed LoRA at cfg ~3.5 for 1–2 steps, then high-noise + speed LoRA at cfg 1, then low-noise +
speed LoRA at cfg 1. It also restores the motion the distill suppresses. Reported (WanGP's LoRA
guide; lightx2v's Wan2.2-Lightning discussion #26), not measured here, and `generate_clip.py` does
not build it yet.

## Common mistakes

| Mistake | Correct approach |
|---|---|
| One expert to dodge the model swap | Both stages, 2/2 split |
| Mixing settings between recipes | Take one recipe whole |
| RGBA / matted start image | Opaque RGB only |
| A camera move on the 4-step recipe at 33 f | 81 f plus the three-sampler split, a camera variant, or a depth pass |
| Stills crawling after a Wan job | Restart ComfyUI |

## Community notes (reported, not fact)

Shift trades motion for calm — raise toward 8–9 if a shot is too busy. A clip that ignores its start
image is a known bug, not a prompt problem.

## Explicit AI freedom

Subject motion, which shots earn a clip, seed, and frame count within the limits above.

## Source

`../../music-video/findings/2026-08-24-production-sessions.md`,
`2026-08-25-wan-fp8-vs-fp16-and-the-mmap-flag.md`, `2026-08-25-clip-chaining.md`; the camera, frame-count
and three-sampler corrections from WI 1591 round 5 (tickets
`docs/projects/asset-harness/research/web-research-wan-camera-scenes.md`); code
`../../music-video/prototypes/generate_clip.py`, `chain_clip.py`; hygiene `../../music-video/license-lane.md`;
the LoRA-free runs, tickets WI 2834 `code.md`; motion on the licence lane, tickets WI 2839 `spike.md` and
`../../rigged-avatars/wan_action/findings/`; attack lengths, tickets WI 2851 `spike.md` and
`../../rigged-avatars/wan_action/findings/wi2851/`; Wan-Animate-2, tickets WI 2784 `spike.md` and
`../../2d/findings/wi2784/`.
