# Findings: the stylized head's toon art lane

**Date:** 2026-11-22
**Track:** rigged-avatars
**Work item:** WI 1364 (ladder step 9a)
**Verdict:** works; the toon look is the owner's to judge.

## What it does

- **UVs.** The UV sphere's own UVs give each of the 400 inset-ring faces zero area, and those rings are where
  the lids and lips are. `set_face_uv` replaces them with a spherical projection about the head centre,
  compressed toward the face (exponents 0.6 in longitude and 0.8 in latitude), with the seam at the back. At
  2048 px the face spans about 1,000 px.
- **Painting** ([`toon_paint.py`](../prototypes/toon_paint.py)). Each texel carries the rest-pose position of
  the surface it covers. Layers are scalar fields over that position: the generator's own `_lid`, `_lipz` and
  brow ellipse, plus ellipses placed by landmark expressions such as `EYE_CZ - EYE_AZ - 0.022`. Each layer has
  a one-texel smoothstep edge, and islands are padded 8 texels. The shade map is the albedo with value × 0.78,
  saturation × 1.2 and hue −15°. The outline mask fades to 0 across an ellipse over the eyes, nose and mouth.
  The eye sheet is painted from the eyeball's own positions.
- **MToon** through the VRM add-on (4.4.0). Face: albedo, shade, outline 2.5 mm in world units × the mask,
  single-sided. Eye: the sheet as both base and shade, so it carries no visible shading. Cavity, suit and hair:
  flat colours with HSV-derived shade colours.
- **Paint spec.** `--paint SPEC.json` lays a palette, a layer list, the shade rule, the eye and the outline over
  `toon_paint.DEFAULT_SPEC`. Unknown keys stop the build.

## Results

| | Default | Z-Anime proportions (WI 1529) |
|---|---|---|
| Generator | 119/119 | 119/119 |
| Gate | 288 (six toon rows) | 288 |
| Morph figures vs WI 1529 | identical | — |

Registration rows on the default head: liner 22/22, lip line 35/35, brow 34/34, skin 141/141 vertices within
0.06 of their colour. Painting the lips 5 mm low fails the lip row, and so does using the primitive's UVs.

[`samples-2026-11-22-toon-art-lane/`](samples-2026-11-22-toon-art-lane/) holds the four textures (the face
maps scaled to 1024), three-vrm's contact sheet of every authored shape and composed preset, and Blender's
previews.

## Found on the way

- **The gate could not load a textured VRM.** Chromium's virtual time does not wait for an embedded image to
  decode. `browser.py` now drives the page over the DevTools pipe in real time; untextured files give the
  same 282 rows as before.
- **The mouth cavity cone was half face.** A depth test on face centres called its rim-side triangles lip.
  Cavity faces are now the faces on the cone's apex.
- **The eyeball's mesh data carries its world position.** The generator's comment said it was origin-centred.

## Not done

- The neutral face reads open-mouthed: the mouth is a 57 × 20 mm aperture by WI 1362's frozen topology, and
  the cavity shows through it. Paint can darken it but cannot close it.
- glTF-Validator's `UNUSED_OBJECT` infos remain for the suit and cavity, whose materials are flat.
- Hair and clothing (WI 1365); the dark flecks at large apertures (WI 2714).
