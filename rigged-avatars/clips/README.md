# clips: library clips retargeted onto our template skeleton

Builds clip sets for MPFB 2's `game_engine` armature (`Human.rig`, 53 bones, built from MPFB's own rig
file in [`target/`](target/)): library clips retargeted by our own headless Blender script, keyed tables
for what the library lacks, a check suite that refuses a bad clip, and a credits list generated from each
clip's licence. WI 2794; the route is WI 1588's discovery.

## Licences come first

No clip is built from a kit whose licence is unrecorded. A kit's licence `.txt` is read in full, archived
in [`licences/`](licences/) with its download date and sha256, and recorded in
[`sources.json`](sources.json); the set command refuses a clip whose kit record, licence file or checksum
is missing or wrong (`records.licence_refusal`). Licences other than CC0 1.0, CC BY 4.0, the Quaternius
Asset License and our own are held for the owner. Nothing is bought until its licence has been read.

Downloaded kits are third-party files and stay out of the repository, under `/srv/3rd/quaternius/` on
`ai`. A set's outputs enter the repository (`out/<set>/`) only when every clip's licence allows its file to
be redistributed on its own (CC0 or ours); otherwise they go to `/srv/3rd/quaternius/clipsets/<set>/`
(`records.may_commit`).

## Commands

| Command | Does |
|---|---|
| `python3 kits.py show ZIP` | extract a downloaded kit beside its zip and print every `.txt` in it |
| `python3 kits.py record KIT ZIP --txt … --licence … --reading …` | archive the licence text and write the kit's record |
| `blender -b --python blender/inspect_source.py -- --source KIT.glb --out F.json` | a kit's bones, rest pose and actions, for writing its bone map |
| `python3 clipset.py sets/SET.json` | build a set: licence gate, Blender on `ai2` (5.2.3, under a reeve reservation), measure, check, assemble |
| `python3 clipset.py sets/SET.json --assemble DIR` | measure, check and assemble clip glbs already in `DIR` |
| `python3 clipset.py sets/SET.json --entry DIR` | write the catalog entry of a set already built in `DIR` |
| `python3 checks.py CLIP.glb --spec SPEC.json` | every check on one clip |
| `python3 sheet.py CLIP.glb OUT.png` | a contact sheet (front and side, six frames) to look at |

A set specification ([`sets/`](sets/)) lists clips with their pack id, source (a kit action with its bone
map in [`maps/`](maps/), or a [`keyed/`](keyed/) table), loop and root mode, whether the clip is grounded
or locomotion, the events to derive, and the set's jerk limit.

## What a set produces

- `<set>.glb`: every clip's animation on `Human.rig` (no mesh), in the set's order. The armature node
  keeps the name `Human.rig`, since Bevy shares clips by node path.
- `<set>_clips.json`: the clip records, each the same object as its animation's `extras`: the `clip` of
  the contracts schema ([`../../contracts/`](../../contracts/)), with its source, licence, skeleton, root
  handling, move speed and how it was measured, contacts, events and checks.
- `<set>_entry.json`: the set's `clip-set` catalog entry, holding the same records. Its licence allows
  redistribution on its own only when every clip's does. The credits list can be made from it alone
  (`contracts_rules.credits`).
- `<set>_pack.json`: the sandbox-classic-pack client's `sequences` (index, id, duration, move speed).
- `CREDITS.md`: generated from the records.

## The retarget

Each mapped bone takes the source bone's world rotation relative to the source's rest, applied to our rest
aligned onto the source's rest directions (or aims along the source bone, for `aim` entries). Only
`pelvis` is translated, by the source hip's offset scaled by the hip-height ratio; an in-place clip loses
its horizontal travel, and every clip records its travel and yaw. A foot lock holds each stance ball still
on the ground at its rest clearance (the moving ground, for in-place clips, at the speed of the kit's
root-motion twin where there is one), and a stance across a loop's seam as one. Keys are written through the slotted action's channelbag, and the
export carries no translation or scale channel on any other bone.

## The checks

glTF-Validator (the binary vendored under `../prototypes/vrm_gate/vendor/`), hygiene, duration, translation,
bones, loop closure, in-place drift, move speed, foot skate, penetration and float, jerk, events and
licence; the set command also validates each record against the contracts schema's `clip`. A check that does not apply
says so and is never a pass. Jerk is held to the source: a retargeted clip's 95th percentile may be at most
1.25 times its source action's, and a keyed clip's the set's limit (by default, the jerkiest library source in
the set). Move speed is checked only against a measurement that did not produce it. Thresholds are in
`checks.LIMITS`, and changes to them are entered in WI 2794's plan as dated amendments.

## Tests

`python3 -m unittest discover -s . -p "test_*.py"` here, on `ai`; and in Blender on `ai2`:
`blender -b --python-exit-code 1 --python blender/test_retarget.py -- --rig target/rig.game_engine.json --work DIR`.
