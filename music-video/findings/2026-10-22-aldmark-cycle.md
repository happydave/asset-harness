# Findings: Aldmark song cycle — the remaining nine songs

**Date:** 2026-10-22
**Track:** music-video
**Verdict:** works; the owner accepted all twelve picks

## Goal

The rest of the Aldmark song book (tickets `docs/projects/aldmark/songs.md`, aldmark WI 2468) after
the owner accepted the tone test's sound ([2026-10-22-aldmark-tone-test.md](2026-10-22-aldmark-tone-test.md)):
seven German songs and two dwarven songs in English.

## Tooling

As in the tone test: ACE-Step 1.5 XL turbo through `select_song.py`, driven by
`prototypes/outputs/aldmark/aldmark_songs.py` with the encoder language set per spec (the pipeline's
own `en` is asset-harness WI 2462); Audiobox Aesthetics; WhisperX `small` for the language check.

## Licensing (commercial / redistribution)

| Artifact | License | Commercial? | Redistribute? | Source |
|----------|---------|-------------|---------------|--------|
| ACE-Step 1.5 weights | MIT | yes | yes | ACE-Step repository `LICENSE` |

- **Effective output license:** MIT weights; cleanliness is per-output under [license-lane.md](../license-lane.md).
- **Vocal flag:** yes. **Intended use:** standalone media artifact, unpublished.
- **Lyric provenance:** authored for the Aldmark project on 2026-10-22; no existing lyrics used as input.

| Check | Gate | Outcome |
|---|---|---|
| Lyric originality | lyrics | pass |
| Voice likeness | candidate-pick | pass: the owner's listen, 2026-10-23 |
| Melodic familiarity | candidate-pick | pass: the owner's listen, 2026-10-23 |
| Prompt hygiene (tags) | lyrics | pass: no artist, song or franchise named |
| Prompt hygiene (shots) | shot-list | n/a: no shots |

## Hardware

`ai2` R9700, reserved through reeve (claim `wi-2468-20261022-2213`, cores 16–19 and the GPU beside a
hoardmq CPU row); preflight 10 ok, 0 fail. A first attempt at 17:24 waited two hours behind
whole-host reservations and never ran.

## Inputs

Tags, lyrics and settings as in the song book; specs written by the run are
`prototypes/outputs/aldmark/*.song.json`. Seeds 4611, 4612, 4613 for each song.

## Result

27 candidates, none truncated (`truncated=True` appears 0 times in the run log). Audiobox CE per
seed, machine pick in bold:

| Song | 4611 | 4612 | 4613 |
|---|---|---|---|
| Die Grauen Zinnen | 7.47 | 6.23 | **7.66** |
| Die Einundvierzigste Nacht | 7.54 | 7.58 | **7.59** |
| Die Goldenen Jahre | **7.76** | 7.71 | 7.56 |
| Lied der Halligen | **7.60** | 7.46 | 7.09 |
| Die Letzte Wächterin | 7.40 | **7.47** | 7.40 |
| Die Schnitterin | 7.47 | **7.71** | 6.17 |
| Das Siebte Feuer | **7.59** | 7.23 | 7.43 |
| The Brief Folk | 7.27 | 7.12 | **7.41** |
| The Quiet Below | 6.32 | **7.18** | 6.72 |

**Language:** WhisperX on 30 s windows at 40, 90 and 140 s of each pick read `de` in all 21 windows
of the seven German picks and `en` in all 6 windows of the two dwarven picks, with the transcripts
close to the sheet (*"Was dort schläft, das wird nicht müde. Es wartet nur auf die Nacht."*; *"And if
they burn, I'll take my axe, and I'll open up the door."*). The accent is the owner's ear.

## Next

- The owner listened on 2026-10-23 and accepted all twelve picks. The Scottish accent does not come
  through cleanly or consistently on the dwarven songs; the owner accepted that rather than re-rolling.
  MP3s of the twelve picks in album order are in
  `prototypes/outputs/aldmark/listen/` (gitignored).
