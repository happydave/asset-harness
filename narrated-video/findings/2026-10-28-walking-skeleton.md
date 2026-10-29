# Findings: walking skeleton — a script to a voice-only 1080p draft cut

**Date:** 2026-10-28
**Track:** narrated-video (composite)
**Verdict:** works

## Goal

Prove the track's whole path on the workstation, before captions, the music bed or a cloned voice
exist (WI 2511). A script with sections, cued shots and a lexicon goes through Kokoro narration,
forced alignment, layout, cards and slates, and a 1920×1080 render. The cuts must land on the words
the script cues.

## Tooling

- **Voice:** Kokoro-82M, snapshot `f3ff3571791e39611d31c381e3a41a3af07b4987`.
  - Run through `kokoro` 0.9.4 and `misaki` 0.9.4 on CPU torch 2.15.0+cpu, in `narrated-video/.venv`
    (`setup_kokoro.sh`).
  - Voice `af_heart`, seed 7, speed 1.0.
  - Weights cached in `narrated-video/models/`.
- **Alignment:** WhisperX 3.8.6's wav2vec2 aligner in `music-video/.venv`, given the known spoken text
  (no transcription).
- **Rendering:** ffmpeg 6.1.1 (Ubuntu build), music-video's shot functions at 1920×1080/30 (WI 2510).
- **Cards:** Pillow 10.2.0, DejaVu Sans.

## Licensing (commercial / redistribution)

| Artifact | License | Commercial? | Redistribute? | Source |
|----------|---------|-------------|---------------|--------|
| Kokoro-82M weights | Apache-2.0 | yes | yes | WI 2499 discovery (Confirmed there) |
| `kokoro`, `misaki` | Apache-2.0 | yes | yes | package metadata, read 2026-10-28 |
| spaCy, `en_core_web_sm` | MIT | yes | yes | package metadata |
| `phonemizer-fork`, `libespeak-ng` (bundled by `espeakng-loader`) | GPL-3.0 | run locally | not redistributed | package metadata; the bundled `.so` |
| WhisperX + torchaudio wav2vec2 | BSD-2-Clause / per music-video's lane | yes | n/a (analysis only) | music-video README |
| DejaVu Sans | Bitstream Vera licence + public-domain changes | yes | yes | `/usr/share/doc/fonts-dejavu-core/copyright` |

- **Effective output license:** the narration audio comes from Apache-2.0 weights. The GPL-3.0
  pieces are tools run in a local venv that is never committed or shipped, so the rendered video does
  not carry their licence. That reading is Supported, not Confirmed; see `license-lane.md`.
- **Safe for a clean/commercial asset pack?** Not applicable; this output is a media artifact.
  `license-lane.md` covers publication.

## Hardware

- **Machine:** workstation, AMD Ryzen 9 7950X3D (32 threads). Everything ran on CPU; no `ai2`.
- **Stack:** Linux 6.8.0, CPU-only torch.

## Inputs

- Script: [`prototypes/inputs/sample.script.json`](../prototypes/inputs/sample.script.json). Three
  sections, seven shots, 178 words, lexicon `KI5` → `K I five`.
- Captures: `truck-drive` is a 15 s synthetic test pattern (`make_synthetic_captures.py`);
  `truck-full` has no file, so it renders as a slate.

## Steps

1. `python3 make_synthetic_captures.py outputs/sample truck-drive=15`
2. `python3 narrate.py inputs/sample.script.json --out outputs/sample`

## Result

- **Output:** `outputs/sample/sample.mp4`, gitignored (10.9 MB). It is 1920×1080, 30 fps, with
  65.73 s of video and 65.73 s of audio for a manifest duration of 65.725 s.
- **Wall time:** 62.9 s for 65.7 s of video. Takes 7.9, 9.5 and 7.7 s, including a Kokoro model load
  of 1.3–2.4 s each. Alignment 6.0 s for 178 words, none low-confidence. Render 31.7 s.
- **Kokoro RTF on CPU:** 0.115, 0.143 and 0.176 per section, synthesis only (one run).
- **Cuts land on the cued words.** Each of the four cue words was checked two independent ways:
  - its aligned start in `manifest.json`;
  - a 1 s cut of the voice track at that time, transcribed by WhisperX `small.en`, which began with the
    cued word every time:
    - "Here is a screenshot." (12.246 s);
    - "KI5 built" (30.529 s);
    - "When the tank is full," (39.755 s);
    - "Captions. Music." (61.402 s).
- **Frames:** [`samples-2026-10-28-skeleton/cue_sheet.png`](samples-2026-10-28-skeleton/cue_sheet.png).
  Columns are the four cues; rows are 0.1 s before and 0.6 s after each boundary. Each column shows
  the previous shot, then the cued one: the Ken Burns screenshot, the capture, the slate, the card.
- **Capture sheet:**
  [`samples-2026-10-28-skeleton/capture-sheet.md`](samples-2026-10-28-skeleton/capture-sheet.md).
  `truck-drive` is ready (15.0 s for a 9.2 s slot, 14 s asked); `truck-full` is missing, with a
  9.6 s slot and 15 s asked. The manifest is beside it.
- **Correction to an inherited claim:** WI 2499 recorded Kokoro as deterministic. That holds only
  when torch's seed is set. Unseeded runs of the same text differed by up to 0.11 in amplitude, while
  seeded takes are byte-identical; the worker seeds every paragraph.
- **A Kokoro take carries about 0.3 s of leading and 0.4 s of trailing silence.** The alignment places
  words on the speech, not the take's edges, so section timing absorbs it.

## Repeatability

Deterministic given the seed: two seeded takes of the same text are byte-identical after
normalisation (`test_nv_voices.py`). Nothing was cleaned up by hand.

## Next

- Captions from the aligned words (WI 2512); the game bus, the ACE-Step bed and loudness (WI 2513);
  run/resume and caching (WI 2514); gated takes and the cloned voice (WI 2515).
