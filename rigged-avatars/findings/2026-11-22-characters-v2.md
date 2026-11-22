# Findings: characters as data in the generator

**Date:** 2026-11-22
**Track:** rigged-avatars
**Work item:** WI 2715 (from WI 2712's spike and the owner's notes on its lineups)

## What changed

- `blender_v1_face_rig.py --char CHAR.json` builds a character. The file sets proportions (`params`), paint
  (`paint`: palette and layers, including the new `grid` layer for kernels, plates and seams), `props`,
  `hair` (`default` or `none`) and `material` (`toon` or `pbr`). Characters live in
  [`prototypes/characters/`](../prototypes/characters/make_chars.py), and
  [`characters/lineup.py`](../prototypes/characters/lineup.py) renders one.
- **Props** ([`props.py`](../prototypes/props.py)): ears, human ears, a nose (a human bump or a button, kept
  6 mm above the mouth), glasses, monocle, wizard hat, hard hat, goggles, top hat, straw hat, antenna, beak
  and mushroom cap. They form one `props` mesh on the head bone, checked by a row.
- **Hair is optional.** The spring-bone chains read as dangly ears, so every character drops them. The
  manifest says `hair` and `props`, and `arkit52.variant` names the contract the gate then holds the file to.
  A bald file must declare no spring bones.
- **Registration rows follow the spec.** Liner, lip line and brow are checked only when painted, against the
  colour the spec paints them. A new row checks that the texel under each front vertex was painted from
  within 2 mm of it, whatever the spec.
- The hair roots and the head collider follow `HS`.

## The owner's notes, applied

No hanging hair anywhere; a nose and ears on every character unless deliberately left out (corn, mushroom
and frog have no ears, and the owl's tufts and beak stand in); the corn person in a straw hat with a nose;
and one plain human with a nose and ears.

![lineup 1](samples-2026-11-22-characters-v2/lineup_1.png)
![lineup 2](samples-2026-11-22-characters-v2/lineup_2.png)

## Results

| | Generator | Gate |
|---|---|---|
| default head (no `--char`) | 120/120; morph figures as before; the albedo moved by 1/255 in 38 brow-band pixels against WI 2714's build (cause untraced; repeat builds are identical) | 288 |
| human, raccoons, corn, owl, robot, fox, mushroom | all rows | 260 (bald, props), owl 245 |
| frog, automaton | all but the flipped-face row (2 and 4 mouth folds, WI 2718) | 260, 254 (PBR) |

The owl's gate failures were blamed on its beak hiding the mouth shapes. WI 2716 refuted that: the owl's
mouth was small and skin-coloured. With a larger, darker mouth the owl passes the gate (260).
