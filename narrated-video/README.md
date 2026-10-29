# Track: narrated-video

**Status:** 🟡 in progress. The **walking skeleton is built** (WI 2511): a script becomes a voice-only
1920×1080 draft cut, with the voice from Kokoro on the workstation or an owner recording, and the shot
cuts on the words the script cues ([findings](findings/2026-10-28-walking-skeleton.md)). **Captions**
are burned in from the same alignment, with an SRT beside the video (WI 2512,
[findings](findings/2026-10-28-captions.md)). The music bed, run/resume and the cloned voice come next
(WIs 2513–2515). Design:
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
| Render: segments, section crossfades, burned captions, voice track, one encode | `nv_render.py` | system + ffmpeg (libass) |
| All of the above | `narrate.py` | system |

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
  - Any shot may set `captions` to `bottom` (default), `top` or `off`. Use `top` where the action is
    at the bottom of the frame. `off` keeps captions out of the picture for that shot, but not out of
    the SRT.

Layout refuses a shot under 1.5 s. It warns about a cue resting on a low-confidence word, and
refuses it with `--final`.

## Captions

Cues are cut from each section's aligned written words: at most two lines of 42 characters, at most
6 s, a new cue after each sentence, and a long sentence split after a comma where it can be. A cue
starts on its first word and ends 0.3 s after its last (never past the next cue or the section's end),
and is shown for at least 0.8 s. They are white DejaVu Sans on a dark box, burned with libass in the
final encode. Caption text that contains `{`, `}` or `\` draws literally. A cue on a low-confidence
word is listed in the manifest's warnings.

## Run

From `prototypes/`:

    python3 narrate.py inputs/sample.script.json --out outputs/sample
    python3 narrate.py <script> --out <dir> --final

`<dir>` holds `narration/`, `alignment/`, `manifest.json`, `capture-sheet.md`, `cards/`, `work/` and
`<name>.srt` and `<name>.mp4`. Owner captures go in `<dir>/captures/<shot-id>.mp4`. `make_synthetic_captures.py`
writes stand-in clips for checking timing. Every stage re-runs each time; resume and caching are
WI 2514.

## Tests

Plain `python3 test_<name>.py` from `prototypes/`, each exiting non-zero on failure:

- `test_nv_script.py`, `test_nv_layout.py`, `test_nv_captions.py`, `test_nv_cards.py`, `test_nv_names.py`;
- `test_nv_voices.py` and `test_nv_align.py` (their Kokoro and WhisperX parts skip without the
  venvs);
- `test_nv_render.py` (renders an 18 s 1080p manifest, and short caption renders).

## Not yet

- Capture audio, the music bed and the loudness target (WI 2513); the output carries the voice only.
- Resume, caching and an on-screen DRAFT mark (WI 2514).
- Takes with gates, and the cloned voice on `ai2` (WI 2515).
