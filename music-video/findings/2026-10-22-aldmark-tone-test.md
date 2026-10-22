# Findings: Aldmark tone test — German and Scots-English vocal songs

**Date:** 2026-10-22
**Track:** music-video
**Verdict:** works; the owner accepted the machine picks

## Goal

Bracket the sound of the Aldmark song cycle (tickets `docs/projects/aldmark/songs.md`, aldmark WI
2461) before generating all twelve songs: the sparsest German song (*Namen im Stein*), the loudest
(*Die Feuerkette*), and a dwarven song in English with a deep male voice and a Scottish accent (*Doon
in the Deep*). Songs only; no video yet.

## Tooling

- **Base model:** ACE-Step 1.5 XL turbo (`acestep_v1.5_xl_turbo_bf16.safetensors`), 8 steps, cfg 1.0
- **Encoders / VAE:** `qwen_0.6b_ace15`, `qwen_4b_ace15`, `ace_1.5_vae`
- **Workflow / nodes:** `generate_song.build_graph` through `select_song.py`, driven by
  `prototypes/outputs/aldmark/aldmark_songs.py`, which reads the song book and sets the encoder's
  `language` from each spec (`de` or `en`); the pipeline itself sends `en` always (asset-harness WI
  2462).
- **Other software:** Audiobox Aesthetics (scoring venv); WhisperX `small` (track venv) for the
  language check below.

## Licensing (commercial / redistribution)

| Artifact | License | Commercial? | Redistribute? | Source |
|----------|---------|-------------|---------------|--------|
| ACE-Step 1.5 weights | MIT | yes | yes | ACE-Step repository `LICENSE` |

- **Effective output license:** MIT weights; cleanliness is per-output under [license-lane.md](../license-lane.md).
- **Safe for a clean/commercial asset pack?** Not applicable: standalone media.
- **Vocal flag:** yes, sung lyrics.
- **Intended use:** standalone media artifact, unpublished test.
- **Lyric provenance:** authored for the Aldmark project with the owner in conversation on 2026-10-22;
  no existing lyrics were used as input.

| Check | Gate | Outcome |
|---|---|---|
| Lyric originality | lyrics | pass |
| Voice likeness | candidate-pick | pass: the owner's listen, 2026-10-22 |
| Melodic familiarity | candidate-pick | pass: the owner's listen, 2026-10-22 |
| Prompt hygiene (tags) | lyrics | pass: no artist, song or franchise named |
| Prompt hygiene (shots) | shot-list | n/a: no shots |

## Hardware

- **Machine / GPU:** `ai2` R9700 (gfx1201), reserved through reeve (claim `wi-2461-20261022-1142`)
- **Stack:** ComfyUI 0.22.0 with `--disable-mmap`; preflight 10 ok, 0 fail

## Inputs

- **Prompts:** tags and lyrics as in the song book; the specs written by the run are
  `prototypes/outputs/aldmark/*.song.json`.
- **Seeds:** 4611, 4612, 4613 for each song.
- **Key params:** *Namen im Stein* 58 bpm, D minor, 190 s, `de`; *Die Feuerkette* 92 bpm, E minor,
  165 s, `de`; *Doon in the Deep* 78 bpm, D minor, 180 s, `en`.

## Steps

1. `python3 preflight.py --stage song`
2. From `prototypes/outputs/aldmark/`:
   `python3 aldmark_songs.py "Namen im Stein" "Die Feuerkette" "Doon in the Deep"`

## Result

Nine candidates, none truncated, all at full length. Audiobox scores (CE / CU / PC / PQ), machine pick
marked:

| Song | Seed 4611 | Seed 4612 | Seed 4613 |
|---|---|---|---|
| Namen im Stein | 7.38 / 7.63 / 5.23 / 8.08 | 7.64 / 7.66 / 5.30 / 8.11 | **7.87** / 7.78 / 5.56 / 8.27 (pick) |
| Die Feuerkette | 6.89 / 7.41 / 6.14 / 7.70 | **7.04** / 7.35 / 5.97 / 7.86 (pick) | 6.98 / 7.42 / 6.19 / 7.79 |
| Doon in the Deep | 7.03 / 7.58 / 5.27 / 7.96 | 7.11 / 7.81 / 5.20 / 8.04 | **7.31** / 7.50 / 5.35 / 8.01 (pick) |

**The German is sung as German.** WhisperX language detection on the picks: *Die Feuerkette* `de`
(0.89) over the first 30 s, with the opening lines transcribed close to the sheet (*"Sieben Feuer auf
sieben Höhen … Brennt das Erste, wird keiner gehen"*). *Namen im Stein* opens with humming, which reads
`en` at 0.54 and transcribes as nonsense; windows at 40, 90 and 140 s read `de` on seeds 4613 and 4611,
transcribing the verses and chorus nearly word for word. *Doon in the Deep* reads `en` (0.86), with
the Scots spellings largely sung (*"we hae kept the old ways here"*). Whether the accent reads as
Scottish is the owner's ear, not this check.

## Repeatability

Deterministic given seed on this recipe (the track's standing finding). Picks are machine-auto; the
owner re-picks with `repick.py` or by naming a seed.

## Next

- The owner listened on 2026-10-22 and accepted the three machine picks.
- Then the remaining nine songs; the language fix (WI 2462) before or alongside.
