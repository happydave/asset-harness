# Findings: calm instrumental music for demos

**Date:** 2026-12-25
**Track:** audio (music)
**Verdict:** works; the owner's picks are open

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

## Next

- The owner picks; the picks then get a seamless loop version with `optimize_audio.py --loop`.
