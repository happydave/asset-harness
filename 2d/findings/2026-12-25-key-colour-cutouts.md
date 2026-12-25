# Findings: key-colour cut-outs in place of BiRefNet

**Date:** 2026-12-25
**Track:** 2d, character-art and 3d-static-props
**Verdict:** works, with the limits below

## Goal

BiRefNet does not pass our licence rule. This replaces it, for pictures we generate ourselves, with a key-colour ground and a
soft keyer that needs no model (WI 3626). The question here is how far that goes: which subjects it cuts out well, and which it
does not.

## Tooling

- **Keyer:** [`cliptools.py still`](../cliptools/README.md#stills)
- **Pictures:** Z-Image Turbo for the hard subjects and the 3D concepts, on `gtr`. Z-Image Turbo with its ControlNet for the
  sprites, Z-Image Base for the emoji, and `ilustmix_v9` for the characters, on `ai2`.
- **Meshes:** ComfyUI v0.37.2 on `gtr`, TRELLIS.2 arm, with no background-removal model on the server.

## Hard subjects

Each subject was painted on the key chosen for it and on a wrong one, two seeds each. The seeds (21, 22) are new: the keyer was
tuned on others. The keyer read a ground in all 24.

| Subject | Chosen key | Result on it | On the wrong key |
|---|---|---|---|
| [Long white hair and beard](samples-2026-12-25-key-colour-cutouts/hard-hair.webp) | green | Usable with a fault: beside a deep cast shadow, the hair's edge is ragged and partly see-through | Magenta: the same fault, worse in one seed |
| [Birdcage of thin black bars](samples-2026-12-25-key-colour-cutouts/hard-bars.webp) | green | Usable with a fault: every bar and gap is right, but a glossy part of the base that mirrors the ground is lost in one seed, and dark bars keep a green tinge | Magenta: more of the base is lost |
| [Clear glass bottle](samples-2026-12-25-key-colour-cutouts/hard-glass.webp) | magenta | Usable: the empty glass is see-through. In one seed the shadow stays, faint | Green: the glass is only half clear, and one shadow stays |
| [Smoky grey goblet](samples-2026-12-25-key-colour-cutouts/hard-darkglass.webp) | green | **Fails:** parts of the bowl and stem are gone | Magenta: fails, worse |
| [Teal dragon](samples-2026-12-25-key-colour-cutouts/hard-nearkey.webp) | magenta | Clean | Green: the body is see-through |
| [Plant with magenta flowers and green leaves](samples-2026-12-25-key-colour-cutouts/hard-plant.webp) | blue | Clean | Green: stems and leaves are gone |

- **The key decides more than the subject does.** The dragon and the plant go from clean to ruined on the wrong one, and nothing
  reports it.
- **Green is the steadier ground.** Its key excess was 68 to 114 over 12 pictures, against 43 to 65 for magenta over 10. The
  keyer refuses under 30. Green stays the default for Z-Image.
- **Turbo paints blue well** (2 of 2). Base did so once in two tries; the other was a framed card, which the keyer refused.
- **Why hair fails beside a shadow:** the shadow leaves little key colour in the ground, and pale hair picks up the ground's
  light, so the two look alike by colour. A rule for pixels brighter than the ground kept more of the outline, but not the hair,
  and was left out. Telling them apart needs shape, which is what a trained model adds.

## Sprites, icons and characters

- [Ship, four-port module and emoji](samples-2026-12-25-key-colour-cutouts/sprites-and-emoji.webp): the ship, the module and the
  hat are clean, and the module's ports still reach the frame.
- **[A warm glow fades to lime over green](samples-2026-12-25-key-colour-cutouts/glow-by-key.webp),** in both seeds. On magenta
  it did not, in two. `glowing-object` now takes magenta.
- [Tiefling](samples-2026-12-25-key-colour-cutouts/tiefling.webp) and
  [half-orc](samples-2026-12-25-key-colour-cutouts/half-orc.webp), through the whole chain to
  [tokens](samples-2026-12-25-key-colour-cutouts/tokens.webp): loose strands of white hair, fur, tusks, horns and tail are clean.
  Both keep the black shadow at their feet, which this style paints with no key colour in it. The tokens crop it off.

## 3D inputs

- [Four different subjects on one multi-view sheet](samples-2026-12-25-key-colour-cutouts/multi-view-crops.webp) came out in their
  own views, each cut out.
- [Crate and birdcage](samples-2026-12-25-key-colour-cutouts/meshes.webp), textured, at a target resolution of 1024. The
  crate is whole and shows no green from any side. Two specks of cast shadow left in its cut-out became faint flakes under it.
- **A tint on part of a prop spreads over its whole texture.** The birdcage's black metal mirrored the green ground on its
  base. As first cut, the texture came out dark teal all over, at a mean of (70, 85, 84). The same cut-out in grey gave
  (70, 70, 71), so the tint was the ground's and not the model's.
- **`--strip-lean` fixes it.** With every lean to the key taken out of the subject, two meshes came out at (79, 80, 85) and
  (89, 89, 89). `generate_concepts.py` now cuts that way.
- One of those two shrank the ring on top to a small loop, and the other seed kept it. The ring is whole in the cut-out.

## Reusable takeaways

1. Choose the key by the subject's colours, warm glows and reflections included, before anything else.
2. Look at each cut-out over a light and a dark ground. The keyer cannot tell a subject in its key's colour from glass.
3. Cut a picture for the 3D lane with `--strip-lean`. A sprite needs it only when it mirrors its ground.
4. Smoky glass fails on green and on magenta. Paint it opaque, or cut it out by hand.
5. Ask for no cast shadow on a pale-haired subject, or choose a seed without a deep one. How well the wording works is untested.
