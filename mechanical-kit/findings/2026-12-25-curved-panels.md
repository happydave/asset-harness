# Findings: a slight curve for flat panels

**Date:** 2026-12-25
**Track:** mechanical-kit
**Verdict:** works, on parts made by a script and on finished `.glb` files with separate, closed solids

## Goal

The body parts a script makes are boxes and plates, so their panels are dead flat and look it. The aim was one tool that takes a part
and a few settings and gives it a slight curve. It was tried on the scripted 4x4 in the `engine-spikes` repository (`truck/`).

The short answer:

- **Slice the panel and move the strips.** Shading tricks on a flat mesh do not hold up.
- **Use a height of 4% of the panel's width.** At 1% the curve is hard to see, 2% can just be seen, and 8% looks bent.
- **It cost 56 to 196 triangles on each of the truck's parts.** The cost depends on the number of strips, not on the strength.

![A truck with flat parts, and with parts curved by 2% and 4%](samples-2026-12-25/truck.jpg)

## Tooling

- **Base model, LoRAs, workflow:** none. No generated content is involved.
- **Other software:** Blender 5.2.6, headless; Godot 4.8 for the pictures.
- **Scripts:** [`curve_panels.py`](../prototypes/curve_panels.py) and [its test](../prototypes/test_curve_panels.py). The
  [README](../README.md#curving-a-flat-panel) has two examples.

## Licensing (commercial / redistribution)

| Artifact | License | Commercial? | Redistribute? | Source |
|----------|---------|-------------|---------------|--------|
| Blender (its output is yours) | GPL | yes | yes | [blender.org](https://www.blender.org/about/license/) |

- **Effective output license:** that of the part put in.
- **Training data:** none.
- **Safe for a clean/commercial asset pack?** yes, if the part put in is.

## Hardware

- **Machine:** `ai`, processor only. A curve takes well under a second.

## Inputs

The settings used on the truck, with a height of 4%:

| Part | Curved | Height | Triangles, flat | Triangles, curved |
|------|--------|--------|-----------------|-------------------|
| Front bumper | across the truck, held at the frame rails, 8 strips | 77 mm | 276 | 344 |
| Rear bumper | the same | 71 mm | 164 | 220 |
| Mudguard | across its width, round the wheel's axis, `fullness` 4, 6 strips | 10 mm | 144 | 328 |
| Side tank | its outer face, both ways, 4 strips each way | 22 mm | 104 | 300 |
| Test door with a window | from sill to roof, 6 strips | 48 mm | 68 | 142 |

Two finished parts of this kit were curved as files: `bumper.glb` went from 108 to 228 triangles, and `hatch_rect.glb`, curved both
ways, from 132 to 648. Curving both ways costs more, because both sides of a panel must be cut into the same triangles.

## Steps

1. Name the panel: the direction or directions it curves in, the way it faces, and a box that leaves its mountings out.
2. Curve it in the part's own script, before it is unwrapped and baked. Where there is only a finished file, use the command.
3. Read the line it prints: which solids it curved, carried and left alone. If a bracket was curved, make the box smaller.
4. Look at the part flat and at two strengths, from the side and against the sky.
5. Check it on the assembled vehicle, against the parts it is fixed to and those beside it.

## Result

Three ways were compared on the same parts by eye:

| Way | Triangles | What it looked like |
|-----|-----------|---------------------|
| Slice and move the mesh | more | A real curve, in outline, shading and shadow. Chosen |
| Curve only in the normal map | same | The outline stays straight, and black slivers show along the edges |
| Curve only in the mesh's normals | same | Hardly visible |

![One door by each way, and at four strengths](samples-2026-12-25/ways-door.jpg)

The picture is from the first trial. The finished tool makes the curved door with 142 triangles, not 148.

What it takes for the curve to look right:

- **Name the panel with a box.** Otherwise brackets are swept along and leave what they are fixed to.
- **Say where the panel stays put.** A bumper bowed between fixed ends leaves the frame; one held at the frame rails does not.
- **Move small parts whole.** A bolt keeps its shape and leans with the strip it stands on.
- **Settle which edges are sharp while the panel is flat.** Judged afterwards, a chamfer turned soft at one strength and not at another.
- **On a finished file, clear the stored normals, sew the seams and merge flat triangles first.** Old normals show as bright smears.

![A mudguard flat and at four strengths](samples-2026-12-25/mudguard-strengths.jpg)

**On the assembled truck** the curved parts still meet the frame and cut into nothing new. At 8% they no longer fit: the mudguard goes
too far into the bed and the tank too far into the cab's floor.

**A trial on a body panel:** the lower sides of the truck's scripted cab, curved as a finished file, sliced cleanly with their doors,
hinges and handles. The corner posts beside them stayed flat, so a step shows there at 4%. A curved cab has to curve its posts too.

![The scripted cab flat, and with its lower sides curved by 2% and 4%](samples-2026-12-25/scripted-cab-trial.jpg)

**All 42 finished files of this kit** were put through the tool with a curve too small to see. Each mesh stayed closed, and the texture
stayed where it was.

**Limits:** a mesh with shape keys or a skin is refused. Generated meshes were not tried: they are one surface, not separate solids. A
bolt that stands across the line between two strips can lift off the panel by a hair.

## Repeatability

The same part and settings give the same bytes.

## Next

- Curve the truck's scripted cab, front end and bed in their builder, posts included.
