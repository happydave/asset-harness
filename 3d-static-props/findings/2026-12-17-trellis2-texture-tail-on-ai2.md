# Findings: the TRELLIS.2 texture tail on `ai2` (gfx1201)

**Date:** 2026-12-17 · **Work item:** WI 3214 (tickets) · **Host:** `ai2`, R9700 (gfx1201), 32,624 MB ·
**Image:** `localhost/wi1600-comfyui:0.37.2` (`64364b38b3e7`) · **Checkout:** ComfyUI v0.37.2 (`830232b8`) ·
**Runbook:** tickets `docs/projects/asset-harness/runbooks/ai2-trellis2-container.md`

## Verdicts

- **The texture tail runs on `ai2`.** Two assets, each in a fresh server, from the graphs `gtr` had run, with only the output
  names changed. Both GLBs have texture coordinates, all four texture maps and no NaN or inf.

  | | Crate (target 1536) | Chair (target 1024) |
  |---|---|---|
  | Time | 490 s | 120 s |
  | VRAM peak, sampled every 5 s | 19,410 MiB | 11,174 MiB |
  | Vertices | 423,656 | 410,506 |
  | Triangles | 698,819 | 697,666 |
  | UV charts | 3,943 | 2,093 |
  | The unwrap guard's fallback | fired | fired |

- **gfx1201 needs `rocm_unwrap_guard` for this.** In both runs the batched solve was refused with
  `HIPBLAS_STATUS_ALLOC_FAILED`, the same error as on gfx1151, and the guard solved on the CPU.
- **`ai2`'s surfaces are rougher than `gtr`'s, on both assets.** The edges of the chair's boards are pitted, its seat has a
  pinhole, and the crate's latches and trim are lumpy. `gtr`'s meshes are clean, apart from short raised marks along the
  crate's lid. With the textures taken off the roughness is still there, so it is in the geometry
  (`samples-2026-12-17/surface_without_texture.jpg`).
- **ComfyUI v0.37.2 did not bring it.** `ai2`'s crate from v0.34.6 (WI 1741) has it too.

## How rough

`mesh_folds.py` gives the share of edges where the surface turns by more than an angle. All meshes have about 699,000
triangles. The crates are one image with one set of seeds; the sidecars confirm it, and the same models and settings, for
the textured one and four of `gtr`'s six.

| Mesh | Host, ComfyUI | over 30° | over 60° | over 120° |
|---|---|---|---|---|
| crate, WI 1741 | `ai2`, v0.34.6 | 5.083 % | 1.351 % | 0.364 % |
| crate, WI 1767, run 1 | `ai2`, v0.37.2 | 8.177 % | 2.975 % | 0.993 % |
| crate, WI 1767, run 2 | `ai2`, v0.37.2 | 5.960 % | 1.928 % | 0.580 % |
| **crate, textured** | `ai2`, v0.37.2 | 7.032 % | 2.336 % | **0.780 %** |
| crate, WI 1745 | `gtr`, v0.34.6 | 6.164 % | 1.058 % | 0.144 % |
| crate, WI 1761 | `gtr`, v0.34.6 | 6.112 % | 1.042 % | 0.144 % |
| crate, WI 1766, three runs | `gtr`, v0.34.6 | 5.359 to 6.134 % | 0.929 to 1.032 % | 0.142 to 0.211 % |
| crate, WI 1751 | `gtr`, v0.37.2 | 6.782 % | 1.476 % | 0.236 % |
| **chair** | `ai2`, v0.37.2 | 3.804 % | 1.375 % | **0.577 %** |
| chair, WI 2112 | `gtr`, v0.37.2 | 1.390 % | 0.275 % | 0.088 % |
| chair, WI 2120 | `gtr`, v0.37.2 | 0.835 % | 0.228 % | 0.096 % |

Over 120°, where the surface folds back on itself, every `ai2` mesh is above every `gtr` mesh of the same object. For the
crate the other two angles do not separate the hosts.

In the textured views (`samples-2026-12-17/textured_ai2_beside_gtr.jpg`) the shapes and colours match at a glance. `ai2`'s
crate has more worn paint, and a marking on one side that `gtr`'s lacks. Its chair has bright specks along the board edges
and greener patches in the base colour map. How much of the paint's difference is the host and how much is chance
is not known: `gtr` has one crate on this version.

## Recommendation

Use `gtr` for assets that will be kept, and `ai2` for trials, until WI 3278 finds the cause. The owner decides.

## What these runs do not show

- **Which stage makes the surface rough.** Both hosts decode one saved latent to within 1e-4 of the same vertex count, so
  the decoder is the least likely. The sampling before it and the remeshing after it have not been compared.
- **Whether it spoils an asset in use.** Nothing was judged at game size or after the cleanup stage.
- **A speed comparison.** The hosts differ in memory, tenants and CPU cores. Eight other cores on `ai2` belonged to another
  work item (WI 2941) during both runs.
- **Pixal3D and multi-view.** Not run on `ai2`.
- **The true VRAM peak.** A 5 s sampler can miss a short one.

## Also learned

- **One fixed sun hid this.** WI 1767 looked at the same roughness in views that were mostly in shadow and reported
  no visible fault. `render_glb.py … even` lights all four sides.
- **Blender's EEVEE does not repeat itself to the pixel.** One script run twice on one mesh differed by one level in up
  to 5 of 262,144 pixels.
