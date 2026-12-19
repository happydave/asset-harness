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
- **It was there before ComfyUI v0.37.2.** `ai2`'s one crate from v0.34.6 (WI 1741) has it too. It is the least rough of
  `ai2`'s four, so v0.37.2 may make it worse; one mesh cannot show that.

## How rough

`mesh_folds.py` gives the share of edge length where the surface turns by more than an angle. All meshes have about 699,000
triangles. The crates are one image with one set of seeds; the sidecars confirm it, and the same models and settings, for
the textured one and four of `gtr`'s six.

| Mesh | Host, ComfyUI | over 30° | over 60° | over 120° |
|---|---|---|---|---|
| crate, WI 1741 | `ai2`, v0.34.6 | 5.914 % | 1.914 % | 0.571 % |
| crate, WI 1767, run 1 | `ai2`, v0.37.2 | 8.092 % | 2.935 % | 0.983 % |
| crate, WI 1767, run 2 | `ai2`, v0.37.2 | 7.052 % | 2.387 % | 0.701 % |
| **crate, textured** | `ai2`, v0.37.2 | 7.109 % | 2.405 % | 0.809 % |
| crate, WI 1745 | `gtr`, v0.34.6 | 4.250 % | 0.612 % | 0.104 % |
| crate, WI 1761 | `gtr`, v0.34.6 | 4.209 % | 0.605 % | 0.103 % |
| crate, WI 1766, three runs | `gtr`, v0.34.6 | 3.946 to 4.228 % | 0.561 to 0.594 % | 0.102 to 0.168 % |
| crate, WI 1751 | `gtr`, v0.37.2 | 4.145 % | 0.699 % | 0.139 % |
| **chair** | `ai2`, v0.37.2 | 4.477 % | 1.502 % | 0.615 % |
| chair, WI 2112 | `gtr`, v0.37.2 | 1.095 % | 0.208 % | 0.083 % |
| chair, WI 2120 | `gtr`, v0.37.2 | 0.700 % | 0.179 % | 0.086 % |

At every angle, each `ai2` mesh is above each `gtr` mesh of the same object.

How far to trust it:
- The measure was written after the roughness had been seen. Its first form counted edges without their length. In that
  form only 120° separated the crates; the review asked for the weighting.
- Long thin triangles and edges with three or more triangles could also raise a score. The reviewer left the first out and
  counted the second as folds, in a separate implementation, and the hosts stayed apart.
- The runs are not all independent. Several of `gtr`'s crates are nearly the same mesh, and so may be `ai2`'s three on v0.37.2.

In the textured views (`samples-2026-12-17/textured_ai2_beside_gtr.jpg`) the shapes match at a glance. `ai2`'s crate has more
worn paint, and a marking on one side that `gtr`'s lacks. Its chair has bright specks along the board edges. The base colour
maps of the three chairs all differ in hue, `gtr`'s two from each other as well, so colour is not put down to the host.

## Recommendation

Use `gtr` for assets that will be kept, and `ai2` for trials, until WI 3278 finds the cause. The owner decides.

*Since 2026-12-19 (WI 3278): the cause is one wrong product in the decimation, and `rocm_bmm_guard` corrects it
([findings](2026-12-19-trellis2-rough-surfaces-on-ai2.md)).*

## What these runs do not show

- **Which stage makes the surface rough.** Two hints, neither a proof:
  - `ai2`'s three v0.37.2 crates have the same raw decode count, 13,205,794 vertices, and the same misshapen latches, but
    their folds over 120° run from 0.701 to 0.983 %. Part of it may come from after the decode.
  - Both hosts decode one saved latent to within 1e-4 of the same vertex *count*. Nobody has compared the positions.
- **Whether it spoils an asset in use.** Nothing was judged at game size or after the cleanup stage.
- **A speed comparison.** The hosts differ in memory, tenants and CPU cores. Eight other cores on `ai2` belonged to another
  work item (WI 2941) during both runs.
- **Pixal3D and multi-view.** Not run on `ai2`.
- **The true VRAM peak.** A 5 s sampler can miss a short one.

## Also learned

- **Four views of a whole object hide this.** WI 1767 looked at two of these crates that way, with two sides in shadow, and
  reported no visible fault. `render_glb.py … even` lights all four sides, but the roughness is plain only close up and
  without the texture: `render_close.py … clay`, beside a mesh of the same object from another host.
- **Blender's EEVEE does not repeat itself to the pixel.** One script run twice on one mesh differed by one level in up
  to 5 of 262,144 pixels.
