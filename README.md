# Asset Harness

Repeatable, AI-leaning pipelines that turn prompts/specs into **game-ready assets**, so the
games can lean on generation instead of manual art/CAD.

**New here?** Start with the [Cold Start guide](docs/cold-start.md) — prerequisites and
a first-asset walkthrough. **Here to make a music video?** The
[music-video operator card](music-video/AGENTS.md) is the whole reading list.

Per-track status lives in the [tracks table](#tracks--status) below; each track's own
`README.md`, `discover.md`, and `findings/` hold the detail.

**Reusing a sample asset?** Not every sample here is cleared for reuse. Read
[Sample assets](#sample-assets) first.

**Names you will meet.** `WI 1234` is a work item in the maintainers' private tracker. `ai`, `ai2`, `ai3` and
`gtr` are our machines, named in the findings because the hardware matters: an RTX 5070 workstation, an AMD
R9700 (gfx1201), an RTX 5090 and a Strix Halo APU (gfx1151). `reeve` is our tool for reserving them; without
it, skip the reservation steps. Scripts that call ComfyUI take `--server` or read `COMFYUI_SERVER`, and
default to `http://127.0.0.1:8188`. Run logs and records under `findings/` are kept as they were written,
paths included.

## How this repo is organized

Work is split into independent **per-asset-class tracks**. Each track is a self-contained
folder with its own discovery notes, prototypes, and findings, and moves through the same
lifecycle:

> **discovery** (what tools/models exist, do they run) → **prototypes** (try them, capture
> outputs + provenance) → **harness** (a documented, repeatable procedure/script).

Outputs are **engine-agnostic**. Consuming games (Phaser/TS, Bevy/Rust, Ebitengine/Go) import
them through a thin, per-engine downstream step that lives in the game repo, not here.

Where an output is destined for a **specific external platform** rather than a game engine, the
platform's demands are written down once in [`docs/delivery-targets/`](docs/delivery-targets/) and
shared across tracks — currently [Slack custom emoji](docs/delivery-targets/slack-emoji.md).

The generation harness is **Python** (ComfyUI's API is Python-native; workflows export as
API-JSON).

## Tracks & status

| Track | Purpose | Status |
|-------|---------|--------|
| [2d](2d/) | Sprites w/ clean alpha, tiling textures, backdrops/skyboxes | 🟢 ships + station kit + spider-miner body; in-game. Also drives small symbolic icons ([Slack emoji](docs/delivery-targets/slack-emoji.md)), and [cliptools](2d/cliptools/README.md) turns key-colour clips into sprite frames, an atlas and QC numbers |
| [pbr-materials](pbr-materials/) | Base color → normal / roughness / AO maps | 🟢 hull + structural + biome terrain libraries; Bevy-ready, in-game |
| [3d-static-props](3d-static-props/) | Image-to-3D meshes + heightmap terrain → cleanup → glTF | 🟡 heightmap-displacement terrain (clean); MoGe=props; TripoSR env-blocked |
| [mechanical-kit](mechanical-kit/) | Parametric Blender kit + AI surface/decals | 🟡 22 AI-textured parts in `parts/` (rover + rocket-domain + fittings), mount-at-origin, for Sounding WI 608. Also [how to build a vehicle from separate parts](mechanical-kit/findings/2026-12-24-vehicle-from-parts.md): scripted running gear, generated bodies; and [a slight curve for flat panels](mechanical-kit/findings/2026-12-25-curved-panels.md) |
| [vfx](vfx/) | AI base particle textures + engine particle systems | 🟡 thruster flame sprites (plume/puff/spark) |
| [audio](audio/) | Generated SFX + music/ambient → ffmpeg post → engine | 🟢 SFX (Stable Audio 3) + ambient music (ACE-Step) → ffmpeg loop post; thruster set in DWA |
| [music-video](music-video/) | *(composite, not an asset class)* Lyric-driven music video: vocal song + stills + clips → assembled cut | 🟡 [license lane](music-video/license-lane.md) written; lyric timing solved (Demucs→WhisperX, 16/16 lines, 39s CPU) |
| [narrated-video](narrated-video/) | *(composite, not an asset class)* Narrated presentation video: script → voice → word-timed cuts over captures, screenshots and cards | 🟡 walking skeleton: Kokoro or an owner recording → forced alignment → 1080p draft cut with slates for unrecorded captures |
| [rigged-avatars](rigged-avatars/) | AI mesh + auto-rig | 🟡 **Prototypes A + B work** (no AI, clean license): (A) rigid robot walks; (B) Kerbal-tier corn-person + **corn→popcorn failure transform** (reuses A rig). AI-mesh comparison = owner-run recipe. **VTuber line:** a skinned stylized head exports as VRM 1.0 + 0.x with 29 authored ARKit morphs and all 52 declared, checked by a headless [validation gate](rigged-avatars/prototypes/vrm_gate/README.md); the look (toon lane) is still to come. [control_render](rigged-avatars/control_render/README.md) renders skeleton, depth, normal and key-colour mannequin control passes from our rigs, with no pose estimator |

Legend: ⚪ not started · 🟡 in progress · 🟢 repeatable harness exists

## Conventions

- **Every prototype records provenance.** Copy [`_template/findings.md`](_template/findings.md)
  into a track's `findings/` and fill it in: model/workflow/version, prompt/seed/params, the
  **hardware it ran on**, and a `works / partial / fails` verdict. AMD failures are recorded,
  not hidden.
- **Every generation records its license chain.** Track the license of the base model **and**
  every LoRA/ControlNet used; the output's effective license is the *most restrictive link*.
  This gates which assets can go into a "clean" (commercially redistributable) pack later.
  Training data that a maker leaves out, or names under a restricted licence without comment, does
  not reject the model by itself. It goes in the training-data register
  in the maintainers' private notes.
- **Local-first.** Try ComfyUI locally before reaching for hosted APIs; if a hosted service is
  used, note why local fell short.
- Large generated outputs and model weights are git-ignored (see `.gitignore`); commit
  *representative samples* small enough to be useful, plus the findings that reproduce them.
- **Eyeball media before pushing.** `python3 tools/media_gallery.py <commit>` writes
  `tmp/media-gallery.html`, a gallery of every `.png`, `.gif`, `.webm` and `.mp4` added or changed since that
  commit (committed, uncommitted, or untracked); with no commit it uses the upstream branch.
  `--ignored DIR` adds the ignored media under DIR (clips, since `*.mp4` is gitignored), which a push
  does not carry.
- **Start a ComfyUI container of the WI 1611 image on `ai2` through the preflight.**
  [`tools/comfyui-container/preflight.sh`](tools/comfyui-container/preflight.sh) removes a dead container's empty
  database lock and runs a bare-container GPU probe with the launch's device flags; it refuses to start ComfyUI, with
  recovery steps, when the probe fails. It never kills or force-removes a container: past its time limit it leaves the
  probe and names it, and it refuses to replace an old container that is still running. A launcher sources it, or runs
  behind it as a wrapper.
- **Before a lane or a new ComfyUI version runs on `ai2`, check its batched matrix products against 65,536.** Past that many
  matrices the R9700 leaves the results unwritten, with no error, in fp16, bf16 and fp32. ComfyUI's Bernini nodes pass it and are not
  safe there. The lanes already checked, and how to check one, are in
  [the findings](3d-static-props/findings/2026-12-19-batched-products-in-ai2-lanes.md).
- **Prompt a model? Read its skill first.** Per-model prompting/usage guides live in
  [`skills/`](skills/) — one per model we drive (Wan2.2 i2v, Z-Image, ACE-Step 1.5, …), capturing the
  wording, settings, and traps already paid for. Add a skill when a new model is validated in-repo.

## Manifest validation (contracts gate)

Sidecar manifests conform to the **Asset Studio contracts schema** (`schema_version 4`).
The schema + a dependency-free validator are **vendored** at [`contracts/`](contracts/)
with a `PIN` recording the pinned contracts version and per-file hashes; the source of
truth lives in the asset-studio repo (`packages/contracts/`).

Twenty-seven committed sidecars are gated, across seven entry classes: `rigged-avatar` (the three
rigid avatars, and the stylized-v1 VRM's sidecar under `rigged-avatars/findings/`, whose
humanoid / expressions / presets / springs blocks are also held to the vendored cross-field rules
in `contracts/contracts_rules.py` — what the schema alone cannot state), `mechanical-part-collection` (the rover parts kit and the creator parts), `sprite-atlas` (the six
2D atlases, and the six older sheets they replace, whose ids end in `-birefnet` and which are not
cleared to ship — the catalog keys sit *beside* the `frames`/`meta` blocks Phaser loads, which are
untouched), `material-set` (the two PBR sample sets), and `audio-collection` (the three audio
sample sets, whose manifests are authored by
[`audio/prototypes/write_audio_manifests.py`](audio/prototypes/write_audio_manifests.py) —
it folds the generators' own `SFX[]`/`TRACKS[]` parameters together with what `ffprobe` measures
from the shipped `.ogg` files), `static-prop` (three generated props, written by
[`3d-static-props/stage/write_prop_entry.py`](3d-static-props/stage/write_prop_entry.py) and not
cleared to ship), and `clip-set` (the clip set `pack12`, written by
[`rigged-avatars/clips/clipset.py`](rigged-avatars/clips/clipset.py)).

**Gate (run before committing any change that touches a manifest or `contracts/`):**

```
python3 tools/validate_manifests.py
```

This is the CI gate under this repo's plain-python check convention (cf.
`2d/prototypes/test_build_atlas.py`). It verifies the vendored files against `PIN`
(hand-edits and un-pinned updates fail), then validates each known sidecar manifest.
**PIN update rule:** contracts updates arrive only by re-running asset-studio's
`packages/contracts/python/vendor_to_harness.py <this-repo>`, which rewrites the vendored
files *and* the PIN together (it also removes vendored files the new PIN no longer names, so a
schema-version bump cannot leave a stale schema behind). Note: the generators do not yet emit the
catalog core fields themselves — if a regenerated manifest fails the gate, re-run asset-studio's
`migrate_sidecars.py` (follow-up work item covers generator emission).

## License

Licensed under either of

- Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE) or
  <http://www.apache.org/licenses/LICENSE-2.0>)
- MIT license ([LICENSE-MIT](LICENSE-MIT) or <http://opensource.org/licenses/MIT>)

at your option.

Unless you explicitly state otherwise, any contribution intentionally submitted
for inclusion in the work by you, as defined in the Apache-2.0 license, shall be
dual licensed as above, without any additional terms or conditions.

**This license covers the harness itself** — the scripts, workflows, and docs in
this repo. It does **not** relicense generated asset outputs.

### Sample assets

Each generated asset carries its own effective license, determined by the *most restrictive link* in its
model/LoRA/ControlNet chain (see [Conventions](#conventions)). Some samples are kept only as evidence and
are **not cleared to ship or redistribute**. Among them:

- anything whose record says `conditional`, or has `commercial_in_game` or `standalone_redistributable` false:
  the generated 3D props, and the older 2D atlases whose ids end in `-birefnet`;
- most `character-art` samples, made with checkpoints we use for personal work only.

Before reusing an asset, read the record beside it and its track's findings. If neither clears it, treat it as
not cleared.

## AI use

AI coding tools, mainly Anthropic's Claude, were used heavily in this project. The maintainers direct the work
and are responsible for what is released.
