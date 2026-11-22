# Findings: spike — characters as data on the stylized head

**Date:** 2026-11-22
**Track:** rigged-avatars
**Work item:** WI 2712
**Verdict:** a new avatar is a data file on the one archetype for 9 of the 10 tried. A snout and bulging eyes
are the limit: face geometry, so archetype work.

## The ten

![lineup 1](samples-2026-11-22-avatar-characters/lineup_1.png)
![lineup 2](samples-2026-11-22-avatar-characters/lineup_2.png)

Each row is one character. The columns are neutral, happy, surprised, wink and three-quarter, rendered in
Blender from each exported VRM 1.0.
[`raccoon_glasses_three_vrm.png`](samples-2026-11-22-avatar-characters/raccoon_glasses_three_vrm.png) is the
gate's three-vrm render of every expression on the raccoon with glasses.

| Character | Reads as itself? | Gate |
|---|---|---|
| raccoon with glasses | yes | 288 |
| raccoon wizard | yes | 288 |
| raccoon engineer | yes | 288 |
| corn person | yes | 288 |
| steampunk automaton (PBR) | yes; hot highlight | 282, toon rows off |
| owl librarian | yes, but the beak hides the mouth | 273, 15 mouth-shape frames unchanged |
| robot host | yes | 288 |
| fox | no: a red panda without a snout | 288 |
| frog bard | weakly: the eyes are not on top | 288 |
| mushroom sprite (wider head) | yes | 288 |

## How

The spike driver `build_character.py` (replaced by `--char` in WI 2715) read a character from
[`chars/`](../prototypes/characters/make_chars.py) (written by `make_chars.py`, since moved), sets the generator's
constants, passes the paint spec as `--paint`, and wraps four generator functions:

- `build_body` adds props built from the head's landmarks and joins them into the torso;
- `auto_skin` weights every prop vertex 1.0 to `head`;
- `toonify` uses PBR instead for the metal face;
- `toon_paint.paint_face` paints the grid under the features.

The weighting is checked, and a control weighted to `chest` fails the check.

## What it found

1. The registration rows assume the default spec: no painted brow, a forehead stripe or a grid fails them
   while the paint is registered.
2. Props have no home: the re-import check pins the object set, so props ride in the torso.
3. Head scale (`HS`) needs the hair and the collider made relative; the driver resets three constants by hand.
4. A snout and eye bulges are geometry inside the morph zones, so they are archetype work.
5. A prop can hide a morph feature: the owl's beak. The gate's pixel rows catch it. **Refuted by WI 2716:**
   the owl without its beak fails the same 15 rows. Its mouth was small and painted the skin colour, so the
   mouth shapes barely changed the image.
6. PBR works for metal but is outside the toon contract.
7. The eye-corner flecks (WI 2714) show plainly on the light faces (robot, fox, frog, mushroom); the raccoons' dark masks hide them.
8. Two of the frog's 58 lip-line vertices sample the wrong colour: unexplained. **WI 2716:** they no
   longer occur. The same 72 mm mouth registers 32/32 before WI 2725's pocket and 29/29 after it. The
   spike-era group had 58 vertices; what changed it was not isolated.
9. The default head's hair chains read as blades and a horn on animals; thinned, they read as whiskers.
