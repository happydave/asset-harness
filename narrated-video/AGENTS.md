# narrated-video — operator card

For an agent **making a narrated video** from a script. Read this, then the README's script section.
Operating the pipeline is not a code change; the workflow governs developing it, not running it.

Everything runs on the workstation. Commands run from `prototypes/`.

## Make a video

1. **Write the script.** Copy `inputs/sample.script.json`. One section per topic. Put `[[shot-id]]`
   before the word each later shot starts on. Add a lexicon entry for any name the voice may misread.
2. **Draft it.** `python3 narrate.py <script> --out outputs/<name>`. This writes the takes, alignment,
   `manifest.json`, `capture-sheet.md`, `<name>.srt` and `<name>.mp4` with captions burned in;
   captures not yet recorded show as slates. If a caption covers the action in a shot, set that
   shot's `captions` to `top` (or `off`).
3. **Hand the owner the capture sheet.** `outputs/<name>/capture-sheet.md` says what to record and for
   how long. Clips go in `outputs/<name>/captures/<shot-id>.mp4`.
4. **Re-run** once clips arrive; the same command resumes. Only what changed is redone: a new clip
   re-renders its section, and a text edit re-voices its section. `run.json` says where the run
   stands. Set a capture's `in_point` in the script when its useful part starts late.
5. **A bed** (`beds` in the script) is generated on `ai2` the first time a run needs it. Before that
   run, reserve the GPU and release it after:
   `reeve reserve --wi <id> --for 30m --cores 16-19 --gpu r9700 --note "<what>" ai2`, then
   `reeve release --wi <id> ai2`. Re-runs reuse the bed and need no reservation.
6. **Final.** Add `--final`: it refuses slates, captures shorter than their slots, and cues on
   low-confidence words.

## Rules

- **The narration is the clock.** Change timing by moving a cue or editing the text, never by editing
  `manifest.json`.
- A shot under 1.5 s is refused: move a cue.
- An owner recording or cloned-voice take never leaves `outputs/` and is never committed.
- Say on the end card that the voice is synthetic (D6).
- A bed's tags must say `instrumental`; the script refuses otherwise. Never give a bed lyrics.

## Never

- Commit anything from `outputs/`, `narrated-video/models/` or `narrated-video/.venv/`.
- Publish a video showing third-party mods without their authors' permission (`license-lane.md`).

## When stuck

- `kokoro-local needs …/.venv`: run `narrated-video/setup_kokoro.sh`.
- `alignment needs music-video/.venv`: that track's venv is missing; see the music-video README.
- A cue on a word read wrong: add a lexicon entry, then re-run.
