# Track: mechanical-kit

**Status:** 🟡 rover part catalog in [`parts/`](parts/) (22 **AI-textured** glb + manifest,
mount-at-origin, metres, modelled Y-up) for Sounding WI 608 — parametric Blender shape + AI PBR surfaces
(pbr-materials). See [discover.md](discover.md), [catalog](findings/2026-06-24-rover-part-catalog.md)
+ [surfaces](findings/2026-06-24-part-surfaces.md) findings. Twenty labour-frame parts for Dust and Steel are in
[`parts-mech/`](parts-mech/README.md): true-size, untextured, coloured by named surface.

## Purpose

Modular mechanical part meshes. **Primary consumer: Sounding's `Part` catalog (WI 608)** — the
voxel-skinning design explicitly defers authored per-part meshes to this track. Catalog now spans
**rover** (tire/rim/suspension/seat/antenna/solar/bumper/**motor**/**battery** + variants),
**rocket-domain** (tank/nose/engine-bell/decoupler/fin), and **fittings** (round+rect hatch,
small+large dish, tablet) — **22 parts** in [`parts/`](parts/). These are mostly revolved solids with
consistent mount points, which whole-mesh AI generation is *worst* at. (DWA is 2D — its modules are
served by the `2d` track.) Part **surfaces** use the pbr-materials **delight pass** (WI 624) so flat
metal/glossy skins read evenly. (See [motor/battery + solar findings](findings/2026-06-25-motor-battery-and-delight-solar.md).)

## Approach (validated)

- Build parts **parametrically in Blender** (bpy primitives + modifiers; geometry nodes optional) —
  primitive shapes, achievable without modeling skill; confirmed runnable headless on `ai2`.
- Let AI supply the **surface**: PBR materials (from [pbr-materials](../pbr-materials/)) + decals.
- Export glTF with **origin at the mount point, metres, cell_size-parameterised** (matching
  Sounding's `Part.mount`), the root node named after the part's ID and a `mount:<id>` node for each mount
  given. [`parts/README.md`](parts/README.md) has the names, the mount data and the file's frame.
- Check the result against the manifest: origin, size, loose pieces, maps and colours
  ([`prototypes/check_parts.py`](prototypes/check_parts.py)).
- Check the shipped parts against a rebuild, by content
  ([`prototypes/compare_parts.py`](prototypes/compare_parts.py)).
- Check the labour-frame parts against the game's content, and put together
  ([`parts-mech/README.md`](parts-mech/README.md#build-and-check)).

## Vehicles

A whole vehicle takes its running gear from scripts like these and can take its body parts from pictures and generated meshes.
[The vehicle findings](findings/2026-12-24-vehicle-from-parts.md) give the steps, what they were shown to do on one truck, and why its
generated parts are not cleared to ship.

## Curving a flat panel

A panel made of boxes is dead flat, which sheet metal hardly ever is.
[`prototypes/curve_panels.py`](prototypes/curve_panels.py) gives a panel a slight curve: it slices the panel into strips and
moves them along a smooth curve. Bolts and hinges on the panel move and lean with it, longer trim curves too, and brackets outside the
box you name stay put. Its `curve` function describes the settings. [The findings](findings/2026-12-25-curved-panels.md) say how strong
a curve to use and what it costs.

In a Blender script, before the part is unwrapped and baked. Saved as `tmp/plate.py`:

```python
import sys
sys.path.insert(0, "mechanical-kit/prototypes")
import bpy
import curve_panels

bpy.ops.mesh.primitive_cube_add(size=1, scale=(0.03, 1.0, 1.2))     # a door-sized plate facing +X
curve_panels.curve(bpy.context.object, along=[(0, 0, 1)], out=(1, 0, 0), rise=0.04)
```

On a finished `.glb`, whose textures stay in place. Directions are in the file's own axes:

```sh
B="$HOME/blender-5.2/blender -b --factory-startup --python-exit-code 1 --python"
mkdir -p tmp
$B tmp/plate.py
echo '{"along": [[1, 0, 0], [0, 0, 1]], "out": [0, 1, 0], "rise": 0.04, "strips": 4}' > tmp/hatch.json
$B mechanical-kit/prototypes/curve_panels.py -- mechanical-kit/parts/hatch_rect.glb tmp/hatch.glb tmp/hatch.json
```

Curve a part before it is baked where you can. A finished file keeps the cuts of its texture layout, which cost extra triangles, and
solids that only butt against each other stay separate. `python3 mechanical-kit/prototypes/test_curve_panels.py` checks both ways.

## Licensing

This kit is fully clean: Blender (GPL — outputs are yours) + our geometry + Z-Image surfaces (Apache). The clean
3D lane, with none of the Hunyuan community-license baggage the `3d-static-props` hero path hit.

## Contents

- `findings/`, `prototypes/` (created when work starts; use
  [`../_template/findings.md`](../_template/findings.md)).
