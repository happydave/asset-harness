# Track: 3d-static-props

**Status (2026-10-04):** the **game-asset stage** ([stage/](stage/README.md), WIs 2092, 2143 and 2158)
takes a TRELLIS.2 prop to a validated glb at its category's budget, choosing the rebuild by shape class,
with LODs, collision, a fixed up axis and scale, and a sidecar, or refuses it. On WI 2120's 27 after its
second pass and the round class on the lathe only: 16 hits (the prototype chain's 9, WI 2092's 13), and
the gate agreeing with the eye on 26
([findings](findings/2026-10-03-game-asset-stage-second-pass.md); the first pass's
[findings](findings/2026-10-03-game-asset-stage.md)).

**Status (2026-09-23):** the working lane is **TRELLIS.2 and Pixal3D through ComfyUI core**
(`prototypes/trellis2-comfyui/`).
- The geometry tail runs on `ai2` (gfx1201, with the GEMM guard) on ComfyUI v0.34.6 (WI 1741) and v0.37.2
  (WI 1767, [findings](findings/2026-12-16-comfyui-v0372-on-ai2.md)).
- The full textured template runs on `gtr` (gfx1151, with the GEMM and unwrap guards; WI 1761),
  producing textured, decimated GLBs. The owner judged the textured crates good against MoGe's
  relief (WI 1602; see `findings/samples-2026-09-23/`).
- **Pixal3D multi-view** runs on `gtr` with ComfyUI v0.37.2 (WI 1751): a four-view turnaround gives a
  recognisable textured asset
  ([findings](findings/2026-09-23-comfyui-v0372-and-pixal3d-multiview.md)). The crate has no
  turnaround yet.
- **Licence:** every model is MIT by its declared licence except the image conditioner, which is
  DINOv3 (Meta's licence) with a NAF upsampler (Apache-2.0), served under an MIT tag by a mirror.
  Each GLB gets a licence sidecar (`lane_sidecar.py`), marked `conditional` until the owner decides
  the conditioner's provenance and the "Built with DINOv3" credit
  ([findings](findings/2026-09-23-trellis2-lane-licence.md), WI 1749). Assets whose sidecar lists BiRefNet were cut out by
  it, and it fails our licence rule: those are not cleared to ship, whatever the owner decides on the other two.
- **TripoSR: abandoned.** The Flowty node was last pushed 2024-06-16 and is GPL-3.0, and TRELLIS.2
  outclasses it.
- **Hunyuan3D: no longer tracked.** Its licence excludes the EU, UK and South Korea, the repo has
  been stale since 2025-10-17, and 3.0/3.1 are closed. The evidence is WI 1591 round 6
  (tickets `docs/projects/asset-harness/research/web-research-orbit-frames-for-3d.md`).
- The text below is the track as it stood on 2026-06-22.

**Former status:** 🟡 discovery done; see [discover.md](discover.md). ⚠️ 3D breaks the clean lane —
Hunyuan3D 2.0 (native ComfyUI, harness ready) is high-quality but **Tencent Community License**.
**Clean plan, routed by hardware:** TripoSR (MIT) on `ai2` first (low friction, best ROCm odds);
TRELLIS.2 (MIT, hero quality) on the NVIDIA workstation (CUDA-heavy, AMD-hostile).

**ROCm result (2026-06-22, see [findings](findings/2026-06-22-triposr-moge-test.md)):**
**MoGe ✅ runs on gfx1201** — first working local 3D on AMD (clean MIT), a textured **2.5D relief**
(single-view, very high-poly → needs decimation; good for terrain/backdrops). **TripoSR ❌** is
blocked *before* the GPU by a Flowty node↔model `state_dict` version mismatch (env fix, not ROCm).
Hunyuan3D weights landed under the wrong loader path (deprioritized — license). So: one working
clean (MIT) 2.5D path; a clean full-object path still needs TripoSR's env fixed or TRELLIS on NVIDIA.

**Cleanup + real use (2026-06-22, [findings](findings/2026-06-22-blender-cleanup-and-moge-terrain.md)):**
Blender 4.0.2 on `ai2` (driven over SSH; `blender_decimate.py`) decimates raw meshes to game LODs
with textures kept (terrain 2.04M→102k faces). **MoGe put to real use on terrain:** a Z-Image
canyon concept → MoGe relief → decimated heightmesh. **But** the MoGe terrain mesh is a degenerate
stretched sliver (deep oblique input → screen-space stretch) — MoGe suits **near/shallow props**
(the crate), not open terrain.
*2026-12-19, WI 3334: both MoGe meshes were damaged by a fault of `ai2`'s card, the lower half of each picture, so they do not show
what MoGe can do on either ([findings](findings/2026-12-19-large-products-in-ai2-lanes.md#the-june-reliefs)). `run_moge.py` now refuses an image above
524,288 pixels.*

**Heightmap-displacement terrain (2026-06-22, the clean terrain path,
[findings](findings/2026-06-22-heightmap-displacement-terrain.md)):** Z-Image top-down albedo →
`make_heightmap.py` (smooth macro relief) → `blender_displace.py` (grid + DISPLACE + albedo) →
**clean 40k-tri textured terrain glb**, no stretch. The right tool for terrain; quality lever is the
heightmap source (luminance now; pluggable for a dedicated heightmap / MoGe-depth). Remaining:
swap this into the Sounding `-- terrainmesh` import (branch holds the bad MoGe mesh), texture downscale.

**Parts of a larger object (2026-12-24, [findings](../mechanical-kit/findings/2026-12-24-vehicle-from-parts.md)):** a truck's cab, front end and
cargo bed, each from its own picture and TRELLIS.2 mesh, reduced to between 2,924 and 4,362 triangles and joined to a scripted chassis. Faces that
cannot be seen from outside must go before the final reduction.

## Purpose

Image-to-3D for static, organic/greeble props (Sounding: computers, debris, rocks, trees).
Single concept image → textured mesh → cleanup → glTF for Bevy.

## Approach (to validate)

- **Local-first:** Hunyuan3D 2.x in ComfyUI (single image → textured mesh).
  ⚠️ Some 3D-gen pipelines use CUDA-only custom ops — verify on the workstation RTX 5070 and
  record AMD (gfx1151/gfx1201) results as data; fall back to hosted (Tripo/Meshy/Rodin) only
  if local proves unworkable.
- **Cleanup stage:** remesh/decimate (Instant Meshes / Blender) → UV → export glTF.

Best suited to organic/irregular shapes — *not* clean modular mechanical parts (see
[mechanical-kit](../mechanical-kit/)).

## Contents

- `findings/`, `prototypes/` (created when work starts; use
  [`../_template/findings.md`](../_template/findings.md)).
