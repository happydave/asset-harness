# Track: rigged-avatars

**A stylized head's vertex positions, face textures and skin weights repeat exactly from build to build (WIs 3195 and
3203, 2026-12-19, Blender 4.2.22):** Blender's UV sphere comes with its faces and some of its edges in a different order
on every run. The eye and mouth carving turned that into vertices up to about 0.0001 mm apart on five heads, 0.53 mm on
`steampunk_automaton`, and one pixel of `bear_cub`'s albedo. The automatic skin weights add up over the faces in their
stored order, so the faces of the mouth pocket, which the extrusion shuffles too, changed the head's weights by up to
0.0019, and the body's sphere the body's by about 0.0000001. The generator now puts the head's sphere, the body's sphere
and the pocket's faces in one order each: 40 builds of each of the 16 heads gave one set of weights a head.
`prototypes/test_weight_order.py` guards it and runs inside Blender on `ai2`: `blender -b --python-exit-code 1 --python
test_weight_order.py`.

The order settles which result the weighting takes. It does not cure what makes some heads sensitive to it: the inner
rings of the mouth pocket fold over themselves, and on some heads the normals at its centre cancel, so that rounding
decides the weights there. `frog_bard`'s settled weights are a result that 120 builds without the order did not give:
they lie 0.0011 from the nearest of those, which lie within 0.0003 of each other. With the head turned 35 degrees and
the lips puckered, the worst pose measured, that moves one vertex inside the mouth by 0.1 mm and the skin by 0.03 mm at
most.

To see whether a change moved anything, compare positions, weights and textures, not files: exported files still differ
from run to run, in the order of the triangles of the eyeballs and of the props made from spheres, and in the
`.vrm0.vrm` in the order of those meshes' vertices and the last digits of those props' normals (6 full builds of each of
five heads). `bear_cub`'s inner ears also show normals up to 0.0001 apart in some builds.

**The head's UV folds are measured and relaxed (WI 2731, 2026-12-01):** the stylized head's UVs are a spherical
projection, and where the surface turns past edge-on to its centre a face triangle folds over in UV and shares
texels with surface points elsewhere. A generator row counts the folded triangles and fails when a texel, on the
front or behind it, is shared by points more than 0.5 mm apart. After the projection, a fold over 0.5 mm seeds a
relax of the UVs of every front fold within 20 mm. Only the fox (5 vertices at its muzzle-tip lip) and the
mushroom (20 at its mouth rim) are relaxed; the fox now passes position registration (0.30 mm-equivalent, was
2.53), and the relax leaves the default head's rows, textures and UVs unchanged. The lid-crease folds stay (under
0.3 mm). The crown and chin poles have no longitude, so each face there gives the pole the mean `u` of its other
two corners (WI 2870, 2026-12-16), and a pattern runs into the pole without smearing or folding. That changes
every head's pole UVs, but not the default's textures. `--negative-control uv-folded` skips the relax, and
`pole-folded` gives the poles one longitude again. An unknown `--negative-control` value, or a control whose
precondition the character does not meet (a hair control without hair, `prop-on-chest` without a prop mesh,
`uv-folded` without a fold to relax), is refused (WI 2880).

**Clip sets from library clips (WI 2794, 2026-11-29):** [`clips/`](clips/README.md) retargets
licence-recorded library clips onto MPFB 2's `game_engine` armature (built from MPFB's own rig file) with
our own headless Blender script, keys what the library lacks, refuses any clip that fails thirteen checks,
and writes the set glb, its clip records, the sandbox-classic-pack sequences and a credits list generated
from each clip's licence. No clip is built from a kit whose licence `.txt` has not been read and archived.
The first set, [`clips/out/pack12/`](clips/out/pack12/CREDITS.md), is the sandbox-classic-pack client's 12
animations: ten from Quaternius's free Universal Animation Library 1 and 2 (CC0), and a two-hand attack and a
ground sit keyed here. UAL 1's `Jump_Start` was refused because its right foot sinks 7.4 cm below its own ground.

**Control passes from our own rigs (WI 2790, 2026-11-27):** [`control_render/`](control_render/README.md) renders, from a rig, a clip and camera directions, an OpenPose-format skeleton drawn from the bones (no pose estimator), per-clip depth, camera-space normals and a grey mannequin on an exact key colour, plus a posed still, headless on `ai2`. It covers Clamor's eight dimetric directions, which `cameras.py` defines once. Face points hide by facing, so back and three-quarter views drop what they cannot see. The robot is the first table; mind its handedness (it faces +Y, so `.L` is its right). [findings](findings/2026-11-27-control-render/findings.md).

**A prop in front of an eye or the mouth fails the generator (WI 2716, 2026-11-22):** a new row projects
each prop vertex from a camera at eye height onto the face and fails if any lands inside the central four-fifths
of an eye or the mouth. Lowering the owl's beak 45 mm fails it with 32 vertices. The owl's earlier gate failures
were not its beak: its mouth was small and skin-coloured. A larger, darker mouth gives generator 111/111 and
gate 260. The fox's one position-registration miss is a UV fold where its strong muzzle rolls the lower lip
edge-on to the spherical projection (WI 2731).

**Head shapes (WI 2720, 2026-11-22):** six shape terms (jaw, chin, cheek, forehead, muzzle, eye bumps)
reshape the head while the default stays exact. They give heart, square and long human faces, a fox with a
real muzzle, a bear cub, and a frog with its eyes on top. The depth, normal, projection and volume helpers
read the one surface function; ear props still sit by the ellipsoid's axes.
[findings](findings/2026-11-22-head-shapes.md).

**Characters are data (WI 2715, 2026-11-22):** `blender_v1_face_rig.py --char CHAR.json` builds a character
from proportions, paint, props, optional hair and toon or PBR. The eleven characters in
[`prototypes/characters/`](prototypes/characters/make_chars.py) follow the owner's notes: no hanging hair, a
nose and ears unless deliberately left out, and a straw hat for the corn person. The gate holds each file to
the contract its manifest declares. [findings](findings/2026-11-22-characters-v2.md).

**The dark flecks around the eyes were flipped faces (WI 2714, 2026-11-22).** `inset_region` folds the
staircase patch border into faces that point into the head, and back-face culling shows the inside of the
shell through each one: 130 on the default head, 238 at Z-Anime proportions. `_untangle` smooths the aperture
loops back onto the ellipsoid, then relaxes only the faces still folded; rim vertices move only along the rim,
and only inside a folded face. A new row counts the flipped faces: 0 on the default, Z-Anime and small heads,
and on eight of the ten WI 2712 characters (the frog keeps 2 mouth folds and the automaton 4, both reported).
[findings](findings/2026-11-22-flipped-faces.md).

**Spike: characters as data (WI 2712, 2026-11-22) — mostly yes.** Ten characters were built on the one
stylized head from a JSON file each: proportions, a paint spec, rigid props on the head bone, an optional
painted grid, and toon or PBR. A spike driver wrapped the generator
without changing it; WI 2715 replaced it with `--char`. Raccoon (with glasses, wizard, engineer), owl, robot, corn, mushroom and a brass
automaton read as themselves, and nine of the ten pass the gate. The tenth, the owl, fails because its beak
hides the mouth shapes. The lineups are rebuilt on WI 2714's fixed head. A fox reads as a red panda and a frog only weakly: a snout and bulging eyes are face
geometry, which the archetype lacks. [findings](findings/2026-11-22-avatar-characters.md).

**The stylized head has a painted toon face (WI 1364, 2026-11-22) — ladder step 9a:** the generator paints
four textures and exports everything under MToon. The textures are a face albedo (brows, lash line, lower lid
line, lips and lip line, blush, nose), a shade map derived from it in HSV, an outline-width mask that is zero
across the mid-face, and an eye sheet (iris, ring, pupil, highlights). [`toon_paint.py`](prototypes/toon_paint.py)
does the painting with numpy. The paint is decided in 3D by the same functions that place the morphs, so lid,
lip and brow paint cannot drift from what deforms them; four registration rows sample the albedo at the lid,
lip-rim, brow and skin vertices. The primitive's UVs left 400 faces, on the inset rings, with zero area, so the head now has
its own projected UVs. `--paint SPEC.json` overrides any part of the default spec. Generator 119/119, gate 288,
with six toon rows. The gate now drives Chromium over the DevTools pipe, because virtual time could not wait
for a texture to decode. **`[human]` open:** the toon look. [findings](findings/2026-11-22-toon-art-lane.md).

**The stylized head takes other proportions (WI 1529, 2026-11-22):** the constants that belong to a feature
now follow it. Inset thickness is a fraction of the patch, the eyeball's radius follows the eye hole and its
depth is fitted to the built shell, a derived brow clears the lid zone, and every morph amplitude scales with
one feature ratio that the manifest carries as `feature_scale`. The gate floors each shape with the same
`arkit52.nominal_mm`. The default head is unchanged (same morph figures, same file sizes), and the Z-Anime
proportions from WI 1371 and a small-featured head now build: generator 107/107, gate 282. Large eyes show dark
corner flecks and shards on blink, which WI 2714 follows up. [findings](findings/2026-11-22-scale-relative-head.md).

**Spike — fit the head to a reference still (WI 1371, 2026-09-17): not yet.** MediaPipe reads our mouth
(gain 1.0) and imposes a human face on everything that makes a character — eye size ≈ 0, eye spacing 0.30,
brows negative — and on a chibi still puts the mouth on the nose. The head's constants *are* its landmarks, so
fitting is closed-form once something reads the reference; nothing tested does. The head could not then take
anime proportions; WI 1529 (below) made its constants relative. [findings](findings/2026-09-17-head-fit-spike.md).

**Spring bones (WI 1366, 2026-09-17) — ladder step 10:** the stylized avatar has hair that a VRM runtime
swings — two side tails and a top lock, **three chains with `center` on the hips and a head sphere collider,
written to both VRM 1.0 and 0.x from one table** (`vrm_export.export_vrm(springs=…)`). Closes WI 925's F1
(colliders must go through the add-on's operators) and F2 (no 0.x spring). The behaviour is **measured, not
eyeballed**: the gate runs three-vrm's simulation headlessly — a head turn swings the tips 49–92 mm, moving
the whole avatar 3 m moves them under 0.3 mm (181–305 mm with no `center`), and a 55° head roll leaves the
hair 1.4 mm inside the collider surface against 29 mm without one. With `center` on the *head*, as WI 925
had it, the same turn moves the hair 0.0 mm. Generator 105/105, gate 282 rows.
[findings](findings/2026-09-17-spring-bones.md). **`[human]` open:** see it move in the Studio inspector.

**Headless VRM validation gate (WI 1367, 2026-09-17) — ladder step 11:**
[`prototypes/vrm_gate/`](prototypes/vrm_gate/README.md) is the one command an avatar work item runs on
its export: `python3 vrm_gate.py AVATAR.vrm --vrm0 AVATAR.vrm0.vrm`. Three stages — Khronos glTF-Validator,
the archetype contract read straight from the file (stdlib Python), and three-vrm in headless Chromium — and
it exits non-zero unless every stage asked for ran and passed. **An authored clip must displace, measured
from the buffer; a declared stub must displace by exactly zero.** It also renders a per-expression contact
sheet for human review and asserts the coordinate frame of both the 1.0 and the 0.x file. 253 rows on a
fresh pair; fifteen defects seen to fail it, five of them through the real exporter. `mrxz/vrm-validator`
was **not** adopted (no release ever, last commit 2024-11-13). [findings](findings/2026-09-17-vrm-gate.md).

**v1 stylized face rig — the archetype contract is frozen (WI 1362, 2026-09-07):**
[`blender_v1_face_rig.py`](prototypes/blender_v1_face_rig.py) delivers **ladder step 6** and settles the
topology question WI 936 left open. Each eye and the mouth is a real **aperture with concentric loops**
(repeated `inset_region`), so a blink is a lid folding shut over an eyeball — measured **17.8 mm open →
0.0 mm shut, with zero displacement at the brow band**, which is exactly what 936's smooth sphere could
not do. Adds **bone-driven gaze** (`eye.L`/`eye.R` → the optional `left_eye`/`right_eye` humanoid slots,
`look_at.type = 'bone'`), so the eight `eyeLook*` clips are legitimate free stubs. **29 authored morphs →
the 13 morph-composed VRM presets with fractional weights, all 52 ARKit clips declared** (23 empty
Perfect-Sync stubs; 16 authored at WI 1362, the tranche of 13 at WI 1363, outer brows first on live
tracker evidence — and WI 1372 turned the head to face +Z, which VRM 1.0 requires), plus expression **override modes** so stacked expressions suppress instead of summing.
The 52 names, preset table and stub reasons now live in [`prototypes/arkit52.py`](prototypes/arkit52.py) —
**the single owner of the clip contract**, imported by the generators. `vrm_export.py` extended again, not
forked. **64/64 automated checks + 3 negative-control classes seen to fail.**
[findings](findings/2026-09-07-v1-face-rig.md). **Owner gate closed 2026-09-07** — sliders driven in the
Studio inspector: *"stylistically rough (as expected), but it does seem structurally correct."* The look is
the toon art lane's job, not this rig's.

**Status:** 🟡 **Prototypes A + B work** (2026-07-09) — both clean-licensed, no AI. **A** (WI 882):
rigid robot walks ([findings](findings/2026-07-09-rigid-robot-walk.md)). **B** (WI 885): Kerbal-tier
corn-person + **corn→popcorn failure transform** ([findings](findings/2026-07-09-corn-person-popcorn.md)).
Discovery complete 2026-07-08 ([discover.md](discover.md)). [visual/manual] owner sign-off pending on
both; AI-mesh comparison (Meshy→UniRig) is an owner-run recipe in the B findings.

**VRM export (WI 925, 2026-07-14):** the corn-person now also exports **VRM 1.0 + 0.x** via
`blender_corn.py --vrm` — 19-bone humanoid map (no re-rig), clean-lane meta, a husk-tuft spring chain,
game-lane `.glb` kept (VRMs drop clips by convention). The reusable exporter is
[`prototypes/vrm_export.py`](prototypes/vrm_export.py); [findings](findings/2026-07-14-corn-vrm.md).
Needs Blender 4.2+ with the saturday06 VRM add-on (on ai2: `~/blender-4.2/blender`, WI 933; as user `notdave` since WI 1524). [visual/manual]
three-vrm browser load pending. This is the VTuber ladder's walking skeleton — it de-risks the export chain
before the WI 926 skinned + shape-key kill-shot. **Until 2026-12-26 these files faced backwards** (WI 3703): corn is now
built facing Blender -Y, glTF +Z, and [`prototypes/avatar_facing.py`](prototypes/avatar_facing.py) checks it.

**Realistic-head ARKit-morph spike (WI 938, 2026-07-15) — works:** de-risks WI 930's head fork on the
MPFB2 CC0 head. [`blender_realistic_head_spike.py`](prototypes/blender_realistic_head_spike.py) generates the
MPFB `default`-rig human → clean **13.4k pure-quad** head, authors **5 ARKit morphs**, exports **VRM 1.0 + 0.x
+ glb** via `vrm_export.py` **unchanged**. Main finding = a **two-technique recipe**: *bone-pose bake* for
skinned articulation (jawOpen — the mouth is skinned to the lip bones, not the jaw group) + *weight-mask
displacement* for localized surface shapes (eyelids, lip corners). **The dense topology gives the clean blink
the WI 936 smooth sphere couldn't** — confirming 936's topology call. Automated: glb + VRM re-import with all
5 morphs, 15/15 humanoid slots, presets bound. [findings](findings/2026-07-15-realistic-head-arkit-spike.md).
**Owner gate closed 2026-07-15** — the inspector review found three real bugs (whole-body jaw leak, a stray
startup `Cube` swept in by the scene-global VRM exporter, a smile masked on the cheek), all fixed that session.
930's gated parts (FLAME/texture/52-shapes) stay deferred.

**MPFB2 body-donor eval (WI 927, 2026-07-15) — qualified:** timeboxed evaluation of **MPFB2** (MakeHuman's
Blender add-on) as a **CC0 skinned-body donor**. Verdict: **no for the current Kerbal-tier stylized
direction** (a primitive-authored body is cheaper *and* a better aesthetic fit; MPFB's realistic 13.4k-quad
mesh would fight the blocky look), **qualified yes as a reserve donor** for any future realistic/semi-realistic
avatar (e.g. deferred WI 930). Every hard gate passed — scripted headless generation works, topology is
production-grade **pure-quad**, the **`game_engine` 53-bone rig maps 1:1 onto our 19-bone VRM humanoid**, and
the **CC0 asset licence is clean** (verified from `LICENSE.md`/`LICENSE.ASSETS.md`; §D disclaims scripted
output; the MakeHuman-standalone automation carve-out — a trap — does **not** apply to MPFB2). Body only:
MPFB2 has **no ARKit shape keys** (bone-based face, WI 923), so face morphs stay ours (WI 936). Harness:
[`prototypes/mpfb2_body_eval.py`](prototypes/mpfb2_body_eval.py); [findings](findings/2026-07-15-mpfb2-body-donor.md).
MPFB2 v2.0.17 installed as a Blender extension on ai2.

**Stylized expressive head (WI 936, 2026-07-15):** [`blender_expressive_head.py`](prototypes/blender_expressive_head.py)
— the first cut of the **stylized head archetype** (WI 923 ladder step 5) and a proper expressive demo for
the Studio VRM inspector. A skinned Kerbal-tier head with **14 authored ARKit morphs** (blinks, eye
wide/squint, brows, jaw, smile/frown) and the **full ARKit-52 declared** (14 bound + 38 empty Perfect-Sync
stubs); eyes/brows/mouth are material regions on the single deformable mesh so the morphs read. VRM 1.0 + 0.x
+ glb via `vrm_export.py`; 14/14 automated + readable by preview render. [findings](findings/2026-07-15-expressive-head.md).
**Owner gate closed 2026-07-15** ("sliders seem to do what they say"); the owner also noted the smooth-sphere
head reads "a little rough", which is why the real v1 rig freezes loop topology instead of inheriting it.

**Kill-shot spike (WI 926, 2026-07-14) — PASSED:** a **skinned** mesh (armature modifier + weights, not
bone-parenting) carrying **four ARKit-named shape keys** (`eyeBlinkLeft/Right`, `jawOpen`, `mouthSmileLeft`)
survives headless Blender → **VRM 1.0 + 0.x** with skin, morph targets, morph names, and expression binds all
intact and re-importable (18/18 automated checks). **The VTuber approach is not dead; the ladder can
proceed.** Second question answered: **VRM export drops glTF animation clips** (both VRMs `animations=0`, the
`.glb` keeps its clip) → the game lane needs its own `.glb`, VRM + `.glb` are two artifacts from one source
scene. Generator [`prototypes/blender_face_spike.py`](prototypes/blender_face_spike.py); the shared
[`vrm_export.py`](prototypes/vrm_export.py) now carries skinning + morph-expression binding (raw ARKit 1:1
customs + composed presets), inherited by the real head (WI 923 step 5). [findings](findings/2026-07-14-face-spike.md);
[visual/manual] three-vrm drive-each-expression pending.

## Purpose

Rigged, animated characters (Sounding player/NPC avatar). The **weakest fit** for AI generation —
deferred until the earlier tracks proved the harness shape, now opened for exploratory discovery
(crew is not gating any game, so this is free exploration).

## Directions (both prototyped)

Two concrete directions, scoped in [discover.md](discover.md), both built via the Blender-primitives
path (no AI, cleanest license):

- **A — Rigid robotic humanoid** (WI 882, **works**): a biped built as an articulated rigid
  part-hierarchy (no skinned deformation) — parametric Blender + hand-authored armature + baked
  idle/walk. Ties to Sounding WI 561.
- **B — Stylized humanoid (Kerbal-tier)** with a **failure-state transform** (WI 885, **works**):
  a corn-cob person that **pops into popcorn** — the live rigged avatar + a `popcorn_burst` asset
  linked by metadata; the engine swaps one for the other on the failure event. Reuses the A rig,
  turned to face the other way. Other concepts (badger, tuber→mash, mushroom→spores, …) are new geometry on the same
  pipeline.

The **failure-transform** is a reusable mechanic: two clean assets (avatar + burst) linked by a
`failure_transform` in the avatar's metadata/`extras`.

## Approach (validated by discovery)

- **A (robot):** no AI in the mesh path — parametric Blender geometry + parts object-parented to an
  armature + **procedural two-bone-IK gait in Rust** (`bevy_animation_graph`). Cleanest license, no
  vendor, ties to Sounding WI 561.
- **B (stylized):** one honest AI attempt — `Meshy free (CC BY 4.0) → UniRig (MIT, local) → own
  animation` — with a hard fallback to a primitive-built Blender Kerbal-tier body if meshes fuse.
- **Licensing gate (confirmed):** the dirty link is **motion data**, not the mesh — **text-to-motion
  is poisoned** (AMASS non-commercial) and **nvdiffrast** (NC) sits under the AI texture stages.
  Never redistribute Mixamo/Meshy/ActorCore animation clips (ship-in-game only); own or procedurally
  generate motion.

## Contents

- [`discover.md`](discover.md) — completed scoping + findings/assessment (tool landscape + licensing).
- `prototypes/`:
  - [`arkit52.py`](prototypes/arkit52.py) — **the ARKit-52 clip contract's single owner**: the 52 names,
    the 18 VRM preset slots, the stylized archetype's authored/stub split with a reason per stub, the
    preset composition table, and the expression override modes. Pure Python; `python3 arkit52.py`
    validates the table with no Blender.
  - [`vrm_export.py`](prototypes/vrm_export.py) — the shared VRM 1.0 + 0.x exporter (humanoid map, meta,
    spring bones, expression binds, bone gaze, scene purge). Extended by each work item, never forked.
  - [`write_avatar_sidecar.py`](prototypes/write_avatar_sidecar.py) — writes the contracts
    `rigged-avatar` sidecar (`<name>_sidecar.json`, schema_version 4) for an exported VRM from its
    `_evidence.json`, `_manifest.json` and the `arkit52` tables: humanoid map, expressions with the
    authored/stub split, preset composition, gaze, spring bones, the three artifacts. Refuses without
    the evidence. `vrm_gate.py` checks a sidecar beside the file against the file; the harness gate
    (`tools/validate_manifests.py`) validates it and runs the cross-field rules.
  - [`blender_v1_face_rig.py`](prototypes/blender_v1_face_rig.py) — the stylized head archetype's v1 face
    rig (WI 1362): aperture loop topology, 16 authored morphs, bone gaze, 64 checks, preview renders.
  - [`blender_robot.py`](prototypes/blender_robot.py) — Prototype A generator (robot: geometry +
    armature + rigid bone-parent + idle/walk + glTF export).
  - [`blender_corn.py`](prototypes/blender_corn.py) — Prototype B generator (corn-person + popcorn
    burst; reuses the A rig).
  - [`avatar_facing.py`](prototypes/avatar_facing.py) — does the corn person's face, toes, left side and walk agree
    with the front its format asks for? Pure Python, on `.vrm` or `.glb`; tests in
    [`test_avatar_facing.py`](prototypes/test_avatar_facing.py).
  - [`bake_glb_extras.py`](prototypes/bake_glb_extras.py) — pure-python: bakes per-clip + root
    `extras` into a glb from its manifest (`--name`, `--merge <clip>`).
  - [`render_clip.py`](prototypes/render_clip.py) / [`render_robot_preview.py`](prototypes/render_robot_preview.py)
    — glb round-trip preview renders. `render_clip.py` films from Blender +Y; `--front-minus-y` films from corn's side.
  - `out/` — `robot.glb`, `corn.glb`, `popcorn_burst.glb` (+ debug gltf + manifests + contact-sheets).
- [`clips/`](clips/README.md) — the clip-set pipeline (WI 2794): licence records, the retarget, keyed
  tables, the checks and the set command.
- `findings/` — [rigid robot walk](findings/2026-07-09-rigid-robot-walk.md) (A),
  [corn-person + popcorn](findings/2026-07-09-corn-person-popcorn.md) (B).
