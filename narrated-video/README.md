# Track: narrated-video

**Status:** 🟡 in progress. The **walking skeleton is built** (WI 2511): a script becomes a voice-only
1920×1080 draft cut, with the voice from Kokoro on the workstation or an owner recording, and the shot
cuts on the words the script cues ([findings](findings/2026-10-28-walking-skeleton.md)). **Captions**
are burned in from the same alignment, with an SRT beside the video (WI 2512,
[findings](findings/2026-10-28-captions.md)). Runs **resume**: a re-run reuses every take, alignment,
segment and section whose inputs are unchanged (WI 2514, [findings](findings/2026-10-28-driver.md)).
The **mix** carries three buses, with the capture audio and an instrumental ACE-Step bed ducked under
the voice, normalised to −16 LUFS (WI 2513, [findings](findings/2026-10-28-mix.md)). The cloned voice
comes next (WI 2515). Design:
[design-narrated-video.md](../../../tickets/docs/projects/asset-harness/design-narrated-video.md).

**Making a video?** Read [`AGENTS.md`](AGENTS.md), the operator card. The rest of this README is the
track's record, for developing the pipeline.

## Purpose

Produce a **narrated presentation video**: a script read by a voice, over owner-recorded screen
captures, screenshots and title cards. The first consumer is an ~8-minute video presenting the Project
Zomboid mods (WI 2501), made to ready the harness for a work presentation.

Like `music-video`, this is a **composite** track: its output is a media artifact, not a
game-importable asset. It composes the TTS lane, ACE-Step (`audio`) for a bed, and music-video's shot
rendering, and adds a timing layer of its own.

**→ [`license-lane.md`](license-lane.md)** names the exposures (voice licence and consent, AI-voice
disclosure, third-party footage, the bed, the font) and the gate for each.

## The one idea: the narration is the clock

In music-video the song fixes every time. Here the chosen narration take does. Each section lasts
lead-in + take + tail, and a shot cued on a word starts 0.15 s before that word. Forced alignment of
the take against the script's own text gives the word times, so the same alignment will place the
captions. Narration and layout run **before** any recording, so the capture sheet can tell
the owner how long each clip must be. Until a clip exists, its shot renders as a **slate**.

## Stages

| Stage | Module | Runs in |
|---|---|---|
| Script: load and validate, cues, lexicon | `nv_script.py` | system `python3` |
| Takes: `kokoro-local` or `owner-recorded`, normalised to mono 48 kHz at −18 LUFS | `nv_voices.py`, `kokoro_worker.py` | system + `narrated-video/.venv` |
| Alignment: known text → word times | `nv_align.py`, `nv_align_worker.py` | system + `music-video/.venv` |
| Layout: `manifest.json` (with caption cues) and `capture-sheet.md` | `nv_layout.py` | system |
| Captions: cues from the aligned written words, SRT, ASS | `nv_captions.py` | system |
| Cards and slates | `nv_cards.py` | system (Pillow) |
| Mix: bed cues, voice, game and bed buses, ducking, loudness, the report | `nv_mix.py` | system + ffmpeg |
| Render: segments, section crossfades, burned captions, the mix, one encode | `nv_render.py` | system + ffmpeg (libass) |
| All of the above, resumable, state in `run.json` | `nv_driver.py`, CLI `narrate.py` | system |

The renderer is a pure function of `manifest.json` and the files it names. Stills and Ken Burns shots
use music-video's `render.py` shot functions at 1920×1080/30 (WI 2510). No module here shares a name
with a music-video module (`test_nv_names.py`), because `nv_render.py` puts music-video's folder on
the import path.

## Setup

- **Kokoro venv:** `narrated-video/setup_kokoro.sh` builds `narrated-video/.venv` with CPU torch and
  `kokoro`. On first synthesis, the weights download into `narrated-video/models/` (`HF_HOME`), and
  spaCy's English model into the venv. Both locations are gitignored.
- **WhisperX:** alignment uses the music-video track's venv, `music-video/.venv`, unchanged.
- **ffmpeg** on `PATH`, and Pillow and DejaVu Sans for the system `python3`.

## The script

A JSON file; [`prototypes/inputs/sample.script.json`](prototypes/inputs/sample.script.json) is a filled
example.

- `voice`: `{"backend": "kokoro-local", "voice": "af_heart", "seed": 7, "speed": 1.0}` or
  `{"backend": "owner-recorded"}`. An owner recording of a whole section goes at
  `<out>/recordings/<section-id>.<wav|flac|m4a…>`.
- `lexicon`: written form → spoken form (`"KI5": "K I five"`). The voice and the aligner get the spoken
  form; the captions will keep the written one.
- `sections`, in order. Each section has an `id`, a `heading`, either `narration` or (silent) a
  `duration`, optional `lead_in` and `tail` (0.5 s and 0.8 s), and its `shots`.
- A **cue** `[[shot-id]]` goes before a word in the narration: that shot starts on that word. A
  section's first shot starts with the section and takes no cue; every later shot has exactly one cue.
  Paragraphs are separated by a blank line.
- Shot kinds, with their fields:
  - `capture`: `record`, what the owner should record; optional `asset` and `in_point`.
  - `still` / `kenburns`: `asset` and an optional `kb` move, as in music-video.
  - `card`: `title` and an optional `subtitle`.
  - A silent section's shots may give a `duration` each.
  - A capture may set `game_db`, the level of its own audio in the mix (default −14).
  - Any shot may set `captions` to `bottom` (default), `top` or `off`. Use `top` where the action is
    at the bottom of the frame. `off` keeps captions out of the picture for that shot, but not out of
    the SRT.

Layout refuses a shot under 1.5 s. It warns about a cue resting on a low-confidence word, and
refuses it with `--final`.

- `beds` (optional): id → `{tags, bpm, key, seed, gain_db}`. The tags must include `instrumental`
  (the bed is instrumental only; `license-lane.md`), and `gain_db` defaults to −20. A section names
  its bed with `bed`. Consecutive sections on one bed share one cue.
- `mix` (optional): `target_lufs` (−16), `true_peak` (−1.0), `voice_db` (0).

## Captions

Cues are cut from each section's aligned written words: at most two lines of 42 characters, at most
6 s, a new cue after each sentence, and a long sentence split after a comma where it can be. A cue
starts on its first word and ends 0.3 s after its last (never past the next cue or the section's end),
and is shown for at least 0.8 s. They are white DejaVu Sans on a dark box, burned with libass in the
final encode. Caption text that contains `{`, `}` or `\` draws literally. A cue on a low-confidence
word is listed in the manifest's warnings.

## The mix

Three buses:

- **voice:** the voice track;
- **game:** each capture's own audio, from its in-point for its slot, faded 0.25 s at each end, at
  its `game_db`;
- **bed:** each cue's ACE-Step instrumental. The cue is generated once per tags, bpm, key, seed and
  length, at its span plus 2 s and up to 180 s; a longer span loops with a 2 s crossfade. It fades in
  over 1.5 s and out over 2 s, at its `gain_db`.

The game and bed buses pass through sidechain compression keyed by the voice. The sum is normalised
in two passes to −16 LUFS, with a −1 dBTP ceiling, and measured again. A result off by more than 1 LU,
or over −0.5 dBTP, is refused with the measurements. `work/mix.json` reports:

- the pre-mix and output loudness;
- the gains and the compressor settings;
- how far the bed ducks under speech, compared over 0.1 s windows with and without voice. It is null,
  with its reason, when either set is empty.

Beds are generated by the driver's bed stage on `ai2`'s ComfyUI, through music-video's song stage
(empty lyrics, the turbo checkpoint), into `<dir>/beds/<key>.flac` with a recipe beside it. Reserve
`ai2` before a run that has a bed to make; `AGENTS.md` has the commands.

## Run

From `prototypes/`:

    python3 narrate.py inputs/sample.script.json --out outputs/sample
    python3 narrate.py <script> --out <dir> --final
    python3 narrate.py <script> --out <dir> --force      # ignore every cache

`<dir>` holds:

- `run.json`, where the run stands;
- `narration/`, `alignment/`, `beds/`, `manifest.json`, `capture-sheet.md` and `cards/`;
- `work/cache/`, the segments and sections, keyed by their inputs, and `work/mix.json`, the mix
  report;
- `<name>.srt` and `<name>.mp4`.

Owner captures go in `<dir>/captures/<shot-id>.mp4`; `make_synthetic_captures.py` writes stand-in
clips for checking timing.

**Resuming.** Every run re-checks every stage, and a stage's work is reused while its inputs are
unchanged:

- a take is keyed on its section's spoken text, the voice settings, and an owner recording's sha256;
- an alignment on its take's bytes and spans;
- a segment on its shot, its duration, its asset's fingerprint, and the frame size and rate (sha256
  up to 64 MiB, size and modification time above that);
- a section on its segments.

Adding a capture re-renders only that capture's segment and section. Editing one section's text
re-voices only that section. The final encode always runs.

**Draft and final.** A draft carries a small DRAFT mark in the top-left corner, and allows slates
and short captures. `--final` removes the mark and refuses slates, short captures and cues on
low-confidence words.

## Tests

Plain `python3 test_<name>.py` from `prototypes/`, each exiting non-zero on failure:

- `test_nv_script.py`, `test_nv_layout.py`, `test_nv_captions.py`, `test_nv_cards.py`, `test_nv_names.py`;
- `test_nv_voices.py` and `test_nv_align.py` (their Kokoro and WhisperX parts skip without the
  venvs);
- `test_nv_render.py` (renders an 18 s 1080p manifest, and short caption and mark renders);
- `test_nv_mix.py`: cues, keys, ducking, loudness, the game bus, looping and the refusals, on tones;
- `test_nv_driver.py`: the whole driver, end to end, with no model. It uses owner recordings made of
  tones and a stub aligner, and checks resume, invalidation, force and failures.

## Not yet

- Takes with gates, the cloned voice on `ai2`, and the assisted and provisional pick modes (WI 2515).
