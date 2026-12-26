# Findings: calm instrumental music for demos

**Date:** 2026-12-25
**Track:** audio (music)
**Verdict:** works; the owner kept 19 of the 24 takes

## Goal

Music to play behind demos: calm, inspirational, no words, with a variety to choose from. Eight styles, three
takes each. Five styles stand on their own in a music-only demo, and three are sparse, for under a voice.

## Tooling

- **Model:** ACE-Step 1.5 turbo (`acestep_v1.5_xl_turbo_bf16`), 8 steps, cfg 1.0, through music-video's song graph
  with empty lyrics and `instrumental` in the tags.
- **Script:** [`prototypes/music/demo_music.py`](../prototypes/music/demo_music.py): `generate`, then `master`.
- **Voice check:** [`prototypes/music/check_instrumental.py`](../prototypes/music/check_instrumental.py), Demucs
  and Whisper `small`, in music-video's venv.

## Licensing

| Artifact | License | Commercial? | Redistribute? | Source |
|----------|---------|-------------|---------------|--------|
| ACE-Step 1.5 (weights) | MIT | yes | yes, with notice | https://github.com/ace-step/ACE-Step-1.5 |

- **Effective output license:** as the [ambient music findings](2026-06-24-ambient-music-ace-step.md). The training
  data's description is the maker's claim.
- **Prompt hygiene:** the tags name genres, instruments and moods, and no artist or song.
- **Melodic familiarity** is the owner's to judge while picking.

## Hardware

`ai2`, R9700, a temporary ComfyUI 0.22.0 on loopback. About 30 s for a 150 s take.

## Inputs

Tags, tempo and key per style are `TRACKS` in the script; seeds 3101, 3102 and 3103. Each take's recipe, graph
included, is written beside its raw FLAC.

## Result

- **Length:** 150 s works in one generation. The takes end on their own before that and leave silence, which
  `master` trims to one second.
- **Clipping:** saved straight from the graph, 17 of the 24 takes had samples at full scale, in runs of up to 117.
  A mono mix hides much of it, so `audio_qc.py`, which measures one, flagged fewer. The graph now turns the audio
  down 6 dB before the save. Outside the clipped samples, all 24 takes are the same music to within 0.00003 of
  full scale.
- **Voice:** Whisper found no words in any of the 24. The control, a song with singing, had a vocal stem 6.0 dB under
  the mix and its lyrics transcribed. The loudest stem here is 38.1 dB under, in `fingerpicked_guitar_3101`. The check
  ran on the first save, which holds the same music.
- **Loudness:** `master` applies gain only, to -16 LUFS or a -1 dBTP peak, whichever comes first. Two `minimal_pads`
  takes stop about 2 LU short of the target, and `cinematic_rise_3103` 0.6.
- **Not judged here:** how the takes sound. The session measured them and did not hear them.

| Take | Use | Seconds | LUFS | True peak (dBTP) | Loudness range (LU) | Vocal stem against mix (dB) |
|---|---|---|---|---|---|---|
| felt_piano_strings_3101 | music | 147 | -16.2 | -1.0 | 5.0 | -60.5 |
| felt_piano_strings_3102 | music | 144 | -16.0 | -5.8 | 3.8 | -60.8 |
| felt_piano_strings_3103 | music | 145 | -16.0 | -2.0 | 9.1 | -60.2 |
| fingerpicked_guitar_3101 | music | 145 | -16.0 | -1.2 | 1.4 | -38.1 |
| fingerpicked_guitar_3102 | music | 145 | -16.0 | -4.0 | 1.9 | -60.2 |
| fingerpicked_guitar_3103 | music | 142 | -16.0 | -3.5 | 2.3 | -59.9 |
| warm_synth_pulse_3101 | music | 145 | -16.0 | -2.9 | 7.0 | -60.0 |
| warm_synth_pulse_3102 | music | 143 | -16.0 | -5.2 | 1.0 | -58.2 |
| warm_synth_pulse_3103 | music | 143 | -16.0 | -4.4 | 3.5 | -60.2 |
| marimba_strings_3101 | music | 145 | -16.0 | -2.4 | 0.8 | -58.8 |
| marimba_strings_3102 | music | 147 | -16.0 | -2.5 | 0.9 | -54.2 |
| marimba_strings_3103 | music | 145 | -16.0 | -1.1 | 1.7 | -58.4 |
| cinematic_rise_3101 | music | 147 | -16.0 | -6.2 | 3.9 | -59.9 |
| cinematic_rise_3102 | music | 140 | -16.0 | -8.6 | 3.3 | -60.3 |
| cinematic_rise_3103 | music | 150 | -16.6 | -1.0 | 8.1 | -57.5 |
| ambient_guitar_3101 | narrated | 146 | -16.0 | -4.9 | 1.4 | -57.3 |
| ambient_guitar_3102 | narrated | 142 | -16.0 | -7.4 | 2.4 | -59.1 |
| ambient_guitar_3103 | narrated | 150 | -16.0 | -1.1 | 7.0 | -60.6 |
| lofi_keys_3101 | narrated | 143 | -16.0 | -2.7 | 6.8 | -59.4 |
| lofi_keys_3102 | narrated | 140 | -16.0 | -4.6 | 4.7 | -57.6 |
| lofi_keys_3103 | narrated | 141 | -16.0 | -1.2 | 3.4 | -46.1 |
| minimal_pads_3101 | narrated | 146 | -18.3 | -1.0 | 7.6 | -60.7 |
| minimal_pads_3102 | narrated | 146 | -16.0 | -3.9 | 3.4 | -61.0 |
| minimal_pads_3103 | narrated | 141 | -17.9 | -1.0 | 2.9 | -61.0 |

## Repeatability

The second run, with the same seeds, gave the same music for all 24 takes. A pick can be made again from its recipe.

## Picks and loops

The owner kept 19 takes, listed as `KEPT` in `demo_music.py`. Each has a looping version from
[`make_loops.py`](../prototypes/music/make_loops.py). A take has a real ending, so `optimize_audio.py --loop`, which
fades a file's end into its start, would leave a dip. `make_loops.py` cuts between two points whose surroundings sound
alike and crossfades 0.5 s there.

- **Difference** is how unlike the two points' surroundings are: 0 is the same, about 2 is unrelated.
- **Tone and level** say where the change across the join ranks among the loop's own changes, as a percentile. The whole
  takes, repeated as they are, rank 99 or 100 for tone in 18 of 19.
- The joins with the least margin are `felt_piano_strings_3102` (tone 98), `lofi_keys_3103` (tone 94),
  `marimba_strings_3103` (level 91), and `fingerpicked_guitar_3103` and `minimal_pads_3101` (difference 0.34).
- The session did not hear the joins; the owner can, on the listening page.

| Take | Loop from the take (s) | Seconds | Difference | Tone | Level |
|---|---|---|---|---|---|
| felt_piano_strings_3101 | 62.6 to 125.9 | 63 | 0.13 | 3 | 45 |
| felt_piano_strings_3102 | 12.6 to 132.6 | 120 | 0.27 | 98 | 35 |
| felt_piano_strings_3103 | 72.7 to 132.7 | 60 | 0.11 | 49 | 75 |
| fingerpicked_guitar_3101 | 9.0 to 129.0 | 120 | 0.01 | 24 | 82 |
| fingerpicked_guitar_3102 | 32.1 to 130.3 | 98 | 0.08 | 33 | 51 |
| fingerpicked_guitar_3103 | 68.1 to 132.8 | 65 | 0.34 | 47 | 2 |
| warm_synth_pulse_3101 | 25.2 to 115.2 | 90 | 0.01 | 86 | 50 |
| warm_synth_pulse_3102 | 24.4 to 125.5 | 101 | 0.16 | 68 | 52 |
| warm_synth_pulse_3103 | 28.5 to 129.5 | 101 | 0.10 | 50 | 27 |
| marimba_strings_3101 | 13.6 to 127.8 | 114 | 0.07 | 8 | 54 |
| marimba_strings_3103 | 16.1 to 136.1 | 120 | 0.06 | 39 | 91 |
| cinematic_rise_3103 | 33.8 to 97.0 | 63 | 0.28 | 68 | 60 |
| ambient_guitar_3101 | 5.7 to 101.7 | 96 | 0.01 | 82 | 77 |
| ambient_guitar_3102 | 19.8 to 129.5 | 110 | 0.04 | 48 | 43 |
| ambient_guitar_3103 | 56.9 to 125.5 | 69 | 0.14 | 74 | 56 |
| lofi_keys_3102 | 2.2 to 134.9 | 133 | 0.07 | 60 | 72 |
| lofi_keys_3103 | 15.7 to 129.4 | 114 | 0.03 | 94 | 30 |
| minimal_pads_3101 | 42.0 to 106.0 | 64 | 0.34 | 64 | 39 |
| minimal_pads_3102 | 2.0 to 138.0 | 136 | 0.12 | 52 | 64 |
