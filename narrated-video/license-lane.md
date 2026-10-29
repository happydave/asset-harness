# narrated-video: the licence lane

What a narrated video is exposed to, and which gate checks each exposure. Like music-video's lane,
this is clean by process: the same pipeline can make a video that is fine to show and one that is
not, depending on whose voice it uses and what the footage shows.

> **Not legal advice.** An operating policy for a hobby/indie pipeline, from the design
> ([design-narrated-video.md](../../../tickets/docs/projects/asset-harness/design-narrated-video.md))
> and the TTS discovery
> ([WI 2499](../../../tickets/docs/pending/2499-ah-local-tts-discovery/discover.md)).

## The exposures

### 1. The voice model's licence chain

- **Kokoro-82M** (the `kokoro-local` voice): Apache-2.0 weights; `kokoro` and `misaki` are
  Apache-2.0. Clean for any use (WI 2499; package metadata read 2026-10-28).
- **The tools behind it:** `phonemizer-fork` and the `libespeak-ng` that `espeakng-loader` bundles
  are GPL-3.0. They run locally inside `narrated-video/.venv`, which is never committed or shipped.
  Reading: the narration they help produce is program output and does not carry their licence.
  *Supported*, not settled; it would matter only if the venv itself were distributed.
- **A cloned-voice model** (WI 2515) is chosen by the listening spike, WI 2503. Higgs TTS 3's grant
  covers a video on the owner's own channel but not clearly a company presentation; that decision is
  the owner's, carried in WI 2503.
- **Gate:** the voice recipe in `narration/<section>.json` names the model and its revision; the
  findings entry for each published video records it.

### 2. Consent for a cloned voice

- Cloning a real person's voice needs their explicit, dated consent. For the owner's own voice, that
  means a dated consent note with the reference clip's sha256 beside it, meeting Higgs TTS 3's
  stricter clause.
- The reference clip, the note, and anything derived from them (a clone prompt, a speaker embedding)
  are kept off every repository. They live only on the workstation, and on `ai2` for the length of
  a run.
- **Gate:** WI 2515's remote backend refuses a cloned-voice run without the consent record. Forward
  reference.

### 3. AI-voice disclosure

- **Decided (D6, 2026-10-28):** a synthetic voice is always disclosed, on the end card and in a
  published video's description, cloned or stock.
- **Gate:** the script's closing card. Checked at the final watch until a driver check exists
  (WI 2514).

### 4. Third-party footage and mods

- Captures show a commercial game, and in the first consumer, mods by other Workshop authors (KI5,
  Autotsar, dede, HoseDown, Better Belts), some carrying their authors' assets.
- **Gate:** WI 2501 holds publication until those authors give permission. A video made only to be
  shown in a room is not "published", but the permission question is the owner's to settle per video.

### 5. The music bed

- Instrumental only: ACE-Step 1.5 (MIT weights) through music-video's song stage with empty lyrics
  and an `instrumental` tag, the rule the `audio` track's beds follow. A vocal bed would bring in
  music-video's lyric and voice-likeness exposures.
- **Gate:** the script refuses a bed whose tags lack `instrumental`. The bed stage always sends
  empty lyrics. Each bed's recipe (`beds/<key>.json`) records its tags, seed, checkpoint and the
  save-time QC.

### 6. The font

- Cards, slates and captions use DejaVu Sans: Bitstream Vera's licence, with DejaVu's changes in the
  public domain (`/usr/share/doc/fonts-dejavu-core/copyright`). Free to use in rendered output.

## What a findings entry records

For each video made for an audience:

- the voice model and revision;
- whether the voice is cloned, and where its consent record is;
- the disclosure line used;
- the footage sources and their permission status;
- the bed's recipe.
