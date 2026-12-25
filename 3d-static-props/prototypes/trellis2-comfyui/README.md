# TRELLIS.2 via ComfyUI core nodes, on gfx1201

Scaffolding from the WI 1600 spike: does ComfyUI 0.34.x's **core** TRELLIS.2 path run on the
32 GiB R9700 (gfx1201) in `ai2`? Short answer: yes, natively, ~270 s per object — but the shipped
template's own `RemeshMesh` step dies on NaN vertices the decode emits. Full findings and evidence:
`tickets/docs/pending/1600-ah-spike-trellis2-comfyui-core-rocm/spike.md`.

Nothing here is production code. It is the smallest thing that produced a decisive result, kept
because the image recipe is the uncertain half of any future containerised ComfyUI worker.

## The image

`Containerfile` builds on the digest-pinned ROCm base WI 1064/1065 proved on this box:
`docker.io/rocm/pytorch@sha256:4449f856…83179e` (ROCm 7.2.4 matching the host, torch 2.10.0, py 3.12).
ComfyUI's source, models, input and output are **runtime bind mounts** — the image pins the stack only.

`check_torch.py` runs as a build step and is the load-bearing assertion: ComfyUI's `requirements.txt`
lists `torch`/`torchvision`/`torchaudio` unpinned, so the build fails loudly if pip ever replaces the
base's ROCm wheels with CUDA ones instead of silently producing a CPU-bound box.

`constraints-0.37.2.txt` pins everything the pip layer installs or upgrades for v0.37.2's `requirements.txt`, so a
rebuild has the same package list (WI 3213). It leaves out two sets: the packages the base image supplies unchanged
(torch and its companions, triton, numpy, pip), which the base's digest fixes, and numba's two (below). The pins are
versions, not hashes. A build against v0.34.6's `requirements.txt` fails on them;
that image's `Containerfile` is the one at `ab78ebf`.

For another ComfyUI version, build once without `-c` (or take an image of it that already works), then make that version's
file from the two package lists and name it in the `Containerfile`:

```
podman run --rm --network none <BASE> python -m pip list --format=freeze > base.txt
podman run --rm --network none <IMAGE> python -m pip list --format=freeze > image.txt
LC_ALL=C comm -13 <(LC_ALL=C sort base.txt) <(LC_ALL=C sort image.txt) | grep -vE '^(numba|llvmlite)==' > constraints-<VERSION>.txt
```

Build again with it and compare the lists: pip does not complain about a package the file does not name.

The image also carries numba (`numba-requirements.txt`: hash-pinned, installed with `--no-deps` so
numpy stays the base image's own). ComfyUI's UV packer (`comfy_extras/mesh3d/uv_unwrap/pack.py`) runs
on the CPU when numba imports. Without it, the packer's torch path demands about 29 GiB of GPU memory
for a 700k-face mesh, and torch keeps that reserved until the next model load (WI 1766).

On `ai2`, run the lane through `ai2_lane.sh` (below) and the tickets runbook
`docs/projects/asset-harness/runbooks/ai2-trellis2-container.md`: killing a container that holds the
R9700 can wedge that host, and the script never does. The bare commands, for reference:

```
podman build -t localhost/wi1600-comfyui:<TAG> -f Containerfile .     # with the checkout's requirements.txt beside it
podman run -d --name wi1600 \
  --device /dev/kfd --device /dev/dri --group-add keep-groups --ipc=host \
  -e ROCR_VISIBLE_DEVICES=0 -e HSA_ENABLE_SDMA=0 \
  -p 127.0.0.1:7121:7121 \
  -v $PWD/ComfyUI:/opt/comfyui:z -v $PWD/models:/opt/comfyui/models:ro \
  -v $PWD/input:/opt/comfyui/input:z -v $PWD/output:/opt/comfyui/output:z \
  localhost/wi1600-comfyui:<TAG> \
  python main.py --listen 0.0.0.0 --port 7121 \
  --disable-mmap --disable-pinned-memory --disable-async-offload
```

`--listen 0.0.0.0` is inside the container; the host-side publish keeps it on loopback. `--listen
127.0.0.1` binds the container's own loopback and is unreachable through the published port.
`--disable-mmap` is an `ai2` host requirement (WI 1054) and applies in a container too. The other two
memory flags are the standing rule for ComfyUI on `ai2` since the wedge of 2026-12-01 (WI 2900).
`ROCR_VISIBLE_DEVICES=0` selects the R9700 over the iGPU.

## The ROCm GEMM guard — required on this card

On this stack (torch `2.10.0+rocm7.2.4`, gfx1201) a matrix product of many rows leaves the rows past a limit **unwritten**, with
no error (WIs 1613, 3334; [every lane and limit](../../findings/2026-12-19-large-products-in-ai2-lanes.md)). In fp32 the limit is
2^19 rows (524,288) at each output width run from 1 to 64 and at some wider ones. In fp16 and bf16 it is 2^20 at 16 or fewer outputs,
and one wide layer, 512 to 128, is wrong in its last row at 2^22 + 1. The shape decoder's per-voxel heads pass it above a million
voxels, which is every decode at 1024 and up: the mesh comes out wrong, with NaN at fp16 and silently different at fp32.
`rocm_gemm_guard/` is a custom-node package that applies every `SparseLinear` in chunks of 2^19 rows on HIP builds; with it the
decode returns the CPU/CUDA reference mesh, deterministically, and faster. It also splits the ConvNeXt blocks' `mlp`, at 2^19 rows
in fp32 and 2^21 in fp16 and bf16, so the shape decode is right with `--fp32-vae` too; the texture decode was not run in fp32.
**Install it into the mounted checkout before launching** — the checkout is a bind mount, so the image cannot carry it:

```
rocm_gemm_guard/install.sh $PWD/ComfyUI     # copies into ComfyUI/custom_nodes/rocm_gemm_guard/
```

The server's log then shows `rocm_gemm_guard: active — TRELLIS.2 SparseLinear layers run in
524288-row chunks`. **`1048576-row chunks` means an older copy, wrong in fp32.** The v0.34.6 rollback in `~/wi1600` has that copy, so run no
`--fp32-vae` from it. `ROCM_GEMM_GUARD=0` in the container's environment switches it off (the
negative control); `=1` forces it on a CUDA build. Gates: `test_rocm_gemm_guard.py` on any host
with torch (no GPU), and `test_trellis2_rocm_guard_live.py` inside the container, which decodes a
saved latent twice and requires the reference vertex count on both runs — the count, not "no NaN",
because an unguarded decode can be wrong with no NaN in it (3 of WI 1613's 10 on v0.34.6). The count
must fall within 1e-4 of the reference (±648 for the crate latent). It is deterministic per device but not
across devices: `ai` and `ai2` give 6,481,922, `gtr`'s GPU 6,481,890 and its CPU 6,482,059. On
v0.37.2 `ai2` gives 6,481,929 and `gtr` 6,481,978. The defect moved it by 587k–1.65M (WIs 1745, 1767).

The gate hands every `--` argument to ComfyUI, so run it under the server's memory flags. Its first
line prints the settings it ran with.

## The batched-product guard: required for the mesh tail on `ai2`

On the same card, an fp16, bf16 or fp32 batched matrix product (`torch.bmm`, and `einsum` through it) of more than 65,536
matrices writes the first 65,536 results and leaves the rest as the memory held them (WIs 3278, 3284;
[every lane checked](../../findings/2026-12-19-batched-products-in-ai2-lanes.md)). ComfyUI's
`DecimateMesh` prices every edge collapse with one such product over millions of edges, so most costs are wrong, the wrong
edges collapse, and the surface comes out pitted. Nothing fails and the triangle count is right.

`rocm_bmm_guard/` is a custom-node package that makes that product in runs of at most 65,536, in the decimation and in
the remesh. Install it like the others: `rocm_bmm_guard/install.sh $PWD/ComfyUI`. The log shows `rocm_bmm_guard:
active`. `ROCM_BMM_GUARD=0` switches it off, `=1` forces it on. `test_rocm_bmm_guard.py` runs on any host with torch;
`test_rocm_bmm_guard_live.py guarded|control` runs in the image on the card.

**It does not make two options safe on `ai2`**: `RemeshMesh` with `qef` on, and `DecimateMesh` with `placement_mode` `qem`.
Both also call a batched solve, which raised a HIP error above 65,536 matrices there. The lane's graphs use neither.

**The v0.34.6 rollback in `~/wi1600` has no `rocm_bmm_guard`: do not run a mesh tail from it on `ai2`.** It makes the same
product and gives the same pitted surface. If the rollback is ever needed, leave `~/wi1600/ComfyUI` as it is and mount a guarded
copy in its place. The two guarded files are the same in both versions, but the guard has not been run on v0.34.6, so run its live
check first. These steps have not been run. On `ai2`, under a claim with at least 75 minutes left, from a folder holding this
directory's files and `preflight.sh`, with `<FOLDER>` an absolute path:

```
mkdir -p <FOLDER>/{input,output,runs,logs}; date -d '<CLAIM END> -0700' +%s > <FOLDER>/UNTIL
cp -a ~/wi1600/ComfyUI <FOLDER>/ComfyUI
rocm_bmm_guard/install.sh <FOLDER>/ComfyUI      # the copy brings rocm_gemm_guard with it
export LANE_ROOT=<FOLDER> LANE_IMAGE=localhost/wi1600-comfyui:0.34.6
nohup setsid ./ai2_lane.sh run <TAG> test_rocm_bmm_guard_live.py guarded > <FOLDER>/logs/<TAG>.log 2>&1 < /dev/null &
```

`serve`, `tail` and `down` need the same two variables, or they use `~/wi1767` and the v0.37.2 image. This is for the geometry
tail: `~/wi1600` has no `rocm_unwrap_guard` either.

## The projection guard: required for Pixal3D on `ai2`

Pixal3D places each voxel on the input picture with two fp32 products, one row per voxel (`comfy/ldm/trellis2/model.py` 739 and 770).
At target 1536 there can be 884,736 voxels, past this card's fp32 limit of 2^19. The voxels past it take their features from the
wrong place in the picture, often with no NaN. `rocm_proj_guard/` hands those functions at most 2^19 voxels at a time. Install it like the others:
`rocm_proj_guard/install.sh $PWD/ComfyUI`. The log shows `rocm_proj_guard: active`. `ROCM_PROJ_GUARD=0` switches it off, `=1`
forces it on. `test_rocm_proj_guard.py` runs on any host with torch; `test_rocm_proj_guard_live.py guarded|control` runs in the image on the card.

**Two things no guard covers on `ai2`**: MoGe on an image above 524,288 pixels with `force_projection` on, which leaves the lower part of the
relief wrong, and `RenderMesh` with `model_3d_info`. `run_api_graph.py` submits any graph it is given, these and the refused
samplers included. The template's MoGe crops to 1024 x 1024 but uses only the field of view, which is solved before the faulty product.

## On `gtr` (Strix Halo, gfx1151)

The same image builds and runs on `gtr` (WI 1745); the procedure is the tickets runbook
`docs/projects/asset-harness/runbooks/gtr-trellis2-container.md`. Differences from `ai2`:
- Neither of `ai2`'s wrong products happens on `gtr`: long products and batches of more than 65,536 were right on both of its torch builds
  (WI 3363; the two findings of 2026-12-19). The guards stay installed and change nothing there.
- no `--disable-mmap`, which doubles resident memory on a unified-memory host;
- no `ROCR_VISIBLE_DEVICES`, because there is one GPU;
- memory is read from GTT with `gtt_sample.sh`, not from `rocm-smi`.

The gfx1201 GEMM defect is absent there (hipBLASLt serves the calls correctly). The 1536 full tail
takes about 21 min against `ai2`'s 5 and peaks at about 25 GB of the shared pool.

### ComfyUI v0.37.2 and Pixal3D multi-view (WI 1751)

`gtr` also runs the lane on v0.37.2, the first tag line with `Pixal3DMultiViewConditioning` (from
v0.36.0). It uses its own checkout `~/wi1745/ComfyUI-0.37.2` and image
`localhost/wi1600-comfyui:0.37.2`, built from the same `Containerfile` with v0.37.2's
`requirements.txt`. That image (`c5db1a05a18c`) predates `constraints-0.37.2.txt`: a rebuild on `gtr` gets `ai2`'s
package list, which differs from it in 29 versions, with five packages added and three gone. The v0.34.6 lane stays
alongside.

`ai2` has the same version beside its v0.34.6 lane, in `~/wi1767/` (WI 1767). The decode gate and the
geometry tail pass there with the GEMM guard, and the gate fails without it on 22 of 22 decodes
([findings](../../findings/2026-12-16-comfyui-v0372-on-ai2.md)). `ai2`'s geometry work runs on v0.37.2, by the
owner's decision of 2026-12-17, with v0.34.6 kept as the rollback.

The TRELLIS.2 texture tail runs there too, with the GEMM and unwrap guards (WI 3214): the crate in 490 s with a 19,410 MiB VRAM peak,
a chair in 120 s with 11,174 MiB. Its surfaces were rougher than `gtr`'s, with pitted edges and lumpy small parts
([findings](../../findings/2026-12-17-trellis2-texture-tail-on-ai2.md)), until `rocm_bmm_guard` (above). Pixal3D ran
once on `ai2`, on v0.34.6 (WI 1600); it has not been run there on v0.37.2, nor has multi-view.

**How rough a mesh is also depends on the sample, on both hosts.** One crate graph with its starting noise changed by a
thousandth gave 0.08 to 0.26 % of edge length past 120 degrees (`mesh_folds.py`) on `ai2` with the guard; `gtr`'s six
crates gave 0.10 to 0.17 %. Finishing one sample twice moved it by at most about 0.02 points. So make an asset that will be
kept from two or three seeds, measure each beside the others with its open edges, look at it close up for pinholes, and
choose ([findings](../../findings/2026-12-19-trellis2-rough-surfaces-on-ai2.md)).

The points below are from `gtr`:

- The GEMM and unwrap guards are still needed there and still fit their targets. The decode gate's gtr reference on
  v0.37.2 is 6,481,978.
- Converting the shipped templates against v0.37.2 needs `--default MoGeInference.refine_steps`. The
  node gained that widget, and the template predates it.
- The multi-view template (`3d_pixal3d_multi_views.json`) takes one turnaround sheet and cuts it with
  fixed pixel boxes into front, left, back and right views. The node wants square views at one scale,
  object filling about 1/1.1 of the frame, `fov` 20 for renders and generators. Its weights are
  `diffusion_models/pixal3d_multiview_int8_convrot` (`fetch_template_models.sh`). Findings:
  [2026-09-23-comfyui-v0372-and-pixal3d-multiview.md](../../findings/2026-09-23-comfyui-v0372-and-pixal3d-multiview.md).

## Models

About 16 GiB for the int8 path, into the bind-mounted `models/` at the paths the repos already use
(`diffusion_models/`, `vae/`, `clip_vision/`, `geometry_estimation/`). Every
repo is tagged MIT, but the conditioner is not MIT underneath: it is DINOv3 (Meta's DINOv3 License)
with NAF (Apache-2.0) bundled. Each file's licence is recorded in `lane_licences.json`, and the reading
is in [the licence findings](../../findings/2026-09-23-trellis2-lane-licence.md) (WI 1749).

| File | Repo |
|---|---|
| `diffusion_models/trellis_2_int8_convrot.safetensors` (5.0 GiB) | `Comfy-Org/TRELLIS.2` |
| `diffusion_models/trellis_2_bf16.safetensors` (9.6 GiB, alternative) | `Comfy-Org/TRELLIS.2` |
| `vae/trellis_2_shape_vae_bf16.safetensors` | `Comfy-Org/TRELLIS.2` |
| `vae/trellis_2_texture_vae_bf16.safetensors` | `Comfy-Org/TRELLIS.2` |
| `clip_vision/dino_v3_L_naf_fp32.safetensors` | `Comfy-Org/Pixal3D` — **not** the TRELLIS.2 repo |
| `geometry_estimation/moge_2_vitl_normal_fp16.safetensors` | `Comfy-Org/MoGe` |
| `diffusion_models/pixal3d_int8_convrot.safetensors` (second arm) | `Comfy-Org/Pixal3D` |

## The input is a cut-out

IMAGE is an 8-bit PNG whose background is transparent, made with `2d/cliptools/cliptools.py still --strip-lean` from a
picture on a key colour (`../shape_set/generate_concepts.py` writes one beside each concept). Without `--strip-lean`, a tint
of the ground on one glossy part [spreads over the whole texture](../../../2d/findings/2026-12-25-key-colour-cutouts.md#3d-inputs).
The graphs take the subject from its alpha,
where the shipped templates run BiRefNet, which does not meet the licence rule of 2026-12-24 (WI 3626). Every script here
that queues an image asks the server for it first, and refuses one with no alpha channel or no transparent pixel, since
ComfyUI would take the whole frame as the subject and say nothing. `input_cutout.py` holds that check and must lie beside
the scripts on the host that queues. Tests: `test_input_cutout.py`.

## Scripts

- `run_trellis2.py IMAGE SEED PREFIX [UNET]` — the shipped template's geometry path in API format,
  node ids matching `3d_pixal3d_trellis2_image_to_model.json` so it can be diffed against upstream.
- `run_trellis2_full.py` — the same plus the stock postprocess tail. Failed at `RemeshMesh` on the
  NaN before the guard (WI 1600); runs with it (WI 1741).
- `glb_probe.py FILE` — NaN/inf census of a GLB's JSON chunk and vertex buffers.
- `glb_repair.py IN OUT` — drop non-finite vertices and any face touching one. **An inspection tool
  for a broken decode, not a pipeline step**: with the guard installed the decode carries no
  non-finite vertex (WI 1741 retired the strip step from the production path).
- `render_glb.py` (via `blender -b -P`) — four-angle render plus mesh stats, for looking at the
  artifact with something other than the stack that made it. One fixed sun leaves some sides in shadow; a third
  argument, `even`, lights all four alike. A rough surface can still pass unseen: use `render_close.py`.
- `gpu_sample.sh [OUT]` — `rocm-smi` busy/VRAM sampling, to tell real GPU work from a CPU fallback.
- `gtt_sample.sh OUT [CONTAINER] [INTERVAL]` — the unified-memory equivalent for `gtr`: GTT used,
  carve-out used, `MemAvailable`, GPU busy, and one container's RSS, one TSV row per interval.
- `schema_dump.py [BASE]` — dump the node schemas this graph depends on from a running server.

WI 1613 (the NaN root cause) added:

- `run_trellis2_decode.py IMAGE DECODE PREFIX [BASE] [SEED_SS] [SEED_SHAPE]` — the geometry path at a
  chosen decode resolution (512 = the shape latent decoded directly, else an upsample target ≥ 1024),
  with the GLB census inline (pure-Python fallback when the host has no numpy).
- `wi1613_latent_io/` — a throwaway custom node pair, `SaveTrellisLatent` / `LoadTrellisLatent`, that
  saves a TRELLIS latent dict whole (`coords`, `coord_counts`, `coord_resolution` included — core
  `SaveLatent` drops them). Copy into `custom_nodes/` of the checkout the container mounts.
- `trellis2_latent_io.py save|decode` — save the latent the decode consumes, or decode a saved one
  (decode-only: ~8.5 GiB, no diffusion model resident), so one latent can be decoded on two vendors.
  `LoadTrellisLatent` keys ComfyUI's cache on the file's mtime: `touch` the file for a real re-decode.
- `bisect_decode.py LATENT [RUNS] [--cpu]` — the decode under forward hooks on every decoder module,
  naming the first one whose output is non-finite. Runs inside the container (`podman exec -w
  /opt/comfyui …`). Must run under `torch.inference_mode` (it does): outside it the autograd graph
  fills the card.
- `repro_linear.py LATENT [REPEATS]` — captures the input to `blocks.3.4.to_subdiv` during one real
  decode, saves it, and re-runs that one matmul in fp16 / bf16 / fp32, by row block and by slice.

WI 1615 added:

- `template_to_api.py TEMPLATE OBJECT_INFO OUT.json --image NAME --prefix P [--set ID=V] [--diff REF]`:
  converts the shipped UI template to an API graph from the server's `/object_info` (dump it with
  `curl …/object_info`). Primitives and switches resolve statically. `--set 316=true` picks the
  TRELLIS.2 arm, and the default is Pixal3D. Previews become `SaveImage`. It stops, naming the node,
  on anything it would otherwise guess. Each `RemoveBackground` becomes an `InvertMask` of the
  `LoadImage`'s mask, through a `CropMask` where the template crops a sheet into views.
  `--default Type.input` lets a widget a newer server added
  take its schema default (WI 1751). `test_template_to_api.py` pins the conversions against
  `fixtures/template_to_api/`.
- `run_api_graph.py GRAPH.json [BASE] [TIMEOUT]`: queue and wait. Exit 0 success, 1 execution error
  (the failing node printed), 2 validation refusal, 3 timeout. A graph with a background-removal
  node, or with an input that is not a cut-out, is refused with 2 and not queued.
- `side_by_side.py OUT.png "LABEL=img.png" …`: a labelled row of renders.

WI 1766 added:

- `mem_probe/`: a custom-node package, inert unless `MEM_PROBE_DIR` is set in the server's
  environment. It wraps the mesh tail's stages (remesh, decimate, `_uv_unwrap`, the LSCM batch, pack,
  apply) and appends one JSON record per call to `$MEM_PROBE_DIR/stages.jsonl`: torch's allocated and
  reserved bytes at entry and exit, the stage's *demand* (peak allocated over entry) and *cache
  growth* (peak reserved over entry), and sysfs GTT. With `MEM_PROBE_CAPTURE=1` it saves the first
  `_uv_unwrap` call's arguments. ComfyUI loads its built-in node files under their path as the module
  name, so the probe wraps every loaded copy of a target's file. Install with
  `mem_probe/install.sh $PWD/ComfyUI`.
- `replay_uv_unwrap.py CAPTURE.pt OUT_DIR --arm T|N [--layout]`: one `_uv_unwrap` call on a captured
  input, in the image, with GTT sampled every 0.1 s in-process. It refuses unless the guard, the probe
  and the packer's numba state match the arm.
- `gtt_hog.py MIB`: holds MIB of GPU memory until killed, a stand-in for another tenant's resident
  models. Name its container `wi1745-…` so the watchdog stops it too.
- `gtt_sample.sh` now stamps milliseconds and adds an `epoch_s` column, for 0.1 s sampling.

WI 1767 added:

- `ai2_lane.sh probe|gate|run|serve|tail|graph|down`: every GPU step on `ai2`, one at a time. It probes the card
  first, reads the kernel log throughout, never kills a container that holds the card, and refuses the
  next step after any doubt, until its `STOP` file is cleared. It needs `preflight.sh` from
  `tools/comfyui-container/` beside it. `test_ai2_lane.sh` tests it offline, with doubles.
- `ai2_lane.sh graph GRAPH.json` (WI 3214): one API graph, textured or not, on the server that `serve` started. The graph
  needs exactly one `Save3DAdvanced` with the prefix `3d/NAME`, and its images in `input/`. `NAME` becomes the run's
  folder, which keeps the graph, the logs, the VRAM samples and the image's ID. Limit 5,400 s (`LANE_GRAPH_LIMIT`).
- `test_gate_flags.py`: the live gate's command line. Run it in the image, with a checkout mounted at
  `/opt/comfyui`; it needs no GPU.

WI 3214 added:

- `render_close.py` (via `blender -b -P`, `-- IN.glb OUT_PREFIX tex|clay`): two close views, textured or as plain clay.
- `glb_textures.py FILE.glb …`: no NaN or inf, texture coordinates, and the four texture maps. Exit 1 if a file fails. Needs
  numpy.
- `mesh_folds.py FILE.glb …`: how rough a surface is, as the share of edge length where it turns by more than 30, 60 and 120
  degrees, with the open edges. For comparing meshes of one object at about one triangle count. Needs numpy, so on
  `ai2` run it in the image. `test_mesh_folds.py` checks it on shapes with known answers.

WI 3278 added:

- `ai2_lane.sh run TAG SCRIPT [ARGS]`: one of this directory's Python files in its own container, with no network. Logs go
  to `runs/TAG`. Limit 3,600 s (`LANE_RUN_LIMIT`). Paths in `ARGS` are the container's: `/opt/comfyui/input` and
  `/opt/comfyui/output`.
- `mesh_stage_probe.py`: which geometry stage makes a mesh rough. It decodes a saved latent, remeshes and decimates a saved
  mesh on the GPU or the CPU, scores the result, and tabulates where batched products go wrong.
- `sampler_probe.py`: runs a graph's sampling with no server, saves the shape latent or the raw mesh, and repeats the
  model's calls on the CPU to compare them.

WI 3284 added:

- `repro_batched.py`: where `torch.bmm` goes wrong, by precision, shape and batch. It needs torch and no other file. With
  `--site-packages DIR` it runs on the torch in `DIR`, such as `ai2`'s `/opt/comfyui-env`. `test_repro_batched.py` tests it
  on any host with torch.
- `batch_sizes.py`: the largest batch that some modules hand to a batched product. Runs in the image, with no GPU.

WI 3334 added:

- `repro_gemm_sites.py`: where a long matrix product goes wrong, by precision, width, length and order, and the same for ComfyUI's own
  functions that make one. `--parts` runs some of it. `test_repro_gemm_sites.py` tests it on any host with torch.
- `moge_step.py MODEL IMAGE SIDES`: MoGe's real step on the card, each pixel checked against its own ray.
- `test_rocm_gemm_guard_mlp_live.py guarded|control`: the card test for the guard's `mlp` split, on made-up rows past each limit.
- `decode_rows.py LATENT RUNS [--guard-off] [--cpu] [--fp32-vae]`: the rows each product of a decode gets, then the vertex count.

WI 1749 added:

- `lane_sidecar.py GLB GRAPH.json --models DIR --checkout DIR [--custom-nodes a,b]`: writes
  `GLB.lane.json`, the asset's licence record and provenance. Both blocks validate against the
  contracts schema's `licenseRecord` and `provenance` definitions (vendored in `contracts/`; pass
  `--contracts` when the lane directory is copied away from the repo). It refuses a graph that loads a
  model with no row in `lane_licences.json`. Run it straight after a run; for an older GLB, name the
  custom nodes that run loaded.
- `lane_licences.json`: one row per model file, with source repository, revision, size and licence,
  read 2026-09-23.

## The unwrap guard: required for the texture tail on both cards

`UnwrapMesh`'s batched fp64 LSCM solve (`comfy_extras/mesh3d/uv_unwrap/parameterize.py`) fails on
gfx1151 with `HIPBLAS_STATUS_ALLOC_FAILED` when hipBLAS refuses the batch, with memory to spare. On gfx1201 the same
error came in both of WI 3214's runs.
`rocm_unwrap_guard/` is a second custom-node package: when that one failure is raised, it reruns
the same call on the function's own CPU branch, and every other error propagates. Install it like
the GEMM guard: `rocm_unwrap_guard/install.sh $PWD/ComfyUI`. The log shows `rocm_unwrap_guard:
active`, and a warning the first time it falls back in a process (it counts every fallback in
`rocm_unwrap_guard.fallbacks`). `ROCM_UNWRAP_GUARD=0` switches it off, `=1` forces it
on. `test_rocm_unwrap_guard.py` runs on any host with torch.

With both guards, both arms of the shipped template produce a textured GLB on `gtr` (WI 1761):
- TRELLIS.2: 1,890 s, 699,494 triangles;
- Pixal3D: 1,090 s, 698,297 triangles.

Each GLB carries base colour, metallic-roughness and occlusion textures at 4096.

The extra ~35 GB that guarded runs once needed was `UnwrapMesh`'s atlas packer, not `RemeshMesh` (WI
1766). The guard only lets the node get that far. Without numba the packer ran on the GPU and
demanded about 29 GiB; the image now carries numba, and the packer demands nothing on the device.
On the rebuilt image the TRELLIS.2 arm peaks at 25.9 GB of GTT from an empty pool, and the Pixal3D
arm at 22.8 GB. Beside a 50,540 MiB stand-in for the owner's resident ComfyUI, the TRELLIS.2 arm
finished at a 76.1 GB peak, with at least 32.6 GiB still available.

## Gotchas

- **`COMFY_DYNAMICCOMBO_V3` inputs are flattened with dotted keys over the API**, not nested:
  `"sign_mode": "udf"` *plus* `"sign_mode.qef": false`. The validator names them `sign_mode.qef`.
- **ComfyUI caches the whole graph**, so resubmitting identical inputs returns the first run's result
  in seconds with every node listed in `execution_cached`. Restart the container for a cold run.
- **This frontend's preview nodes pass their input through.** A consumer wired from a
  `PreviewImage`/`MaskPreview` gets the preview's input; a converter must follow the link.
- **`--cpu-vae` does not work with these nodes** — the sparse conv3d gets weights on CPU and
  activations on CUDA and raises.
