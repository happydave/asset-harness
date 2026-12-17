# music-video prototypes — ComfyUI client conventions

Throwaway prototypes driving ComfyUI on `ai2`. They all share one hard-won rule about **waiting on
jobs** — captured here so it stops being re-learned (it cost WI 1013/1015/1018 real time, incl. a lost
overnight batch).

## The waiting rule (WI 1020)

**Wait on the server's terminal job state, never a wall-clock cap and never a `pgrep` on a client
process.**

- A job **absent from `/history`** is *still pending or running* → keep waiting. It is NOT a timeout.
  (The old `while time.time()-t0 < timeout` discarded finished clips whose run outlasted a guessed
  timeout — a cold no-LoRA 720p clip is ~108 min and blew a 100-min cap.)
- The optional `--timeout` on the clients is a **backstop**, not a cap: default is to wait
  indefinitely, and if a backstop is set and exceeded, the client exits **with the `prompt_id` and the
  recovery command**, never by throwing the result away.
- A job is only "failed" if the **server** says `error`, or it **vanished** (absent from both
  `/history` and `/queue` past a short grace — a submit failure, the one case indefinite waiting must
  not apply to).
- Batches sequence on **job/artifact state**, never `while pgrep client.py` (that wedged the WI 1018
  batch for ~6 h when one client timed out).

All of this lives in **`comfy_client.py`** — use it, don't hand-roll a wait loop:

```python
import comfy_client
paths = comfy_client.run_job(server, graph, out_stem, kinds=("videos",), backstop=None, label="shot1")
```

## Files

- **`run_brief.py`** — the driver (WI 1180): brief JSON → every stage in order, resumable via
  `run.json`; assisted pauses (exit 3) / provisional drafts; re-pick handling. `brief.schema.json` +
  `inputs/*.brief.json`. **`test_run_brief.py`** — 60 checks.
- **`preflight.py`** — run before a session: server, `--disable-mmap`, queue + load-hang fingerprint,
  last-job-was-Wan, recipe artifacts (names imported from the generators), workstation ffmpeg, track
  venvs. Every failure prints its fix; exit 1 on any FAIL. Read-only, stdlib + requests.
  **`test_preflight.py`** — 57 checks (`python3 test_preflight.py`), all probes faked.
- **`select_song.py`** — the song stage (WI 1176): spec JSON → sweep (all seeds queued up front,
  each waited on) → QC vetoes (truncation; then, read by aligning each take, one whose repeated sections
  depart from its sheet, and one with a whole section of the sheet low) → Audiobox CE rank → auto-pick →
  `<name>.song.json`; `--into` lands it in a manifest. A spec's optional `language` (default `en`) reaches the encoder and the record.
  **`test_select_song.py`** — 67 checks, sweep and scorer faked; **`test_generate_song.py`** — 17.
  **`scoring/score_audiobox.py`** — Audiobox-only scorer for the stage (venv), with its determinism control.
- **`cull_stills.py`** — the still stage (WI 1177): `sweep` → score (`scoring/score_stills.py`, venv)
  → group-relative cull → shuffled lettered sheets + `pick_form.md` + `_tile_key.json`; `apply-form`
  → owner picks with reasons; `provisional` → machine-provisional drafts. **`test_cull_stills.py`** —
  37 checks (calibration replay on the archived corpora + fakes for client/scorer/tiler).
- **`clip_candidates.py`** — the clip stage (WI 1178): `sweep` N Wan candidates for one video shot
  from a non-adjacent source still → objective gates (integrity; seam + acuity when chained) → motion
  report → strip sheet + the shared form; `apply-form` (shared); `provisional` (first survivor,
  labelled). **`test_clip_candidates.py`** — 35 checks, every side effect faked.
- **`comfy_client.py`** — shared helpers: `queue`, `wait_for_history` (the rule above),
  `download_outputs`, `run_job` (queue→wait→download), `fetch_from_history`.
- **`fetch_from_history.py`** — recover a finished prompt's outputs after the fact
  (`--pid <id>` or `--filename <substr>`), for when a client exited before downloading.
- **`run_batch.py`** — run a list of clip specs sequentially, each keyed on job state; one clip's
  failure is caught and the batch continues.
- **`generate_clip.py`** — Wan2.2 i2v; its defaults **are** the delivered recipe (two-stage 2/2 split, both
  LoRAs, fp8, 1280×720 × 33 f). `--fp16` is the precision-sensitive exception, 3× slower.
  `--no-lora`, `--high-steps` and `--last-image` serve the licence lane (`skills/prompting-wan-i2v`);
  **`test_generate_clip.py`** — 74 checks, all faked.
  **`generate_still.py`** — opaque Z-Image text-to-image. **`generate_song.py`** — ACE-Step 1.5
  song-with-lyrics. All three use `comfy_client`.
- **`generate_clip_single.py`** — an **abandoned** single-expert Wan variant, kept as a record of the
  experiment. Do not use it for delivery; see its header and
  [findings](../findings/2026-08-24-production-sessions.md).
- **`chain_clip.py`** — chain N i2v links into one continuous shot: generate → clean the last frame →
  generate from it → concat, then measure every seam against the local adjacent-frame norm. Resumable
  at link granularity. **`test_chain.py`** — 20 checks (`python3 test_chain.py`), GPU-free.
- **`loop_finish.py`** — wrap-crossfade a rendered cut into a seamless loop: the material at the loop
  point crossfades onto the head, so the join is *adjacent source material* rather than two unrelated
  ends. `--blend-at` puts the dissolve at the **end** (default — a single pass opens clean) or the start;
  the two are rotations of one cycle and loop identically. Measures both joins (video against the local
  **and** the keyframe-boundary norm; audio for discontinuity at the boundary and level across the
  dissolve) and reports the codec padding. **`test_loop.py`** — 49 checks (`python3 test_loop.py`),
  GPU-free.
- **`timeline.py`** — the lyric timeline (JSON + LRC); every alignment route emits it. Its
  `repeat_consistency` compares a repeated section's renditions. **`test_align_replay.py`** replays
  `fixtures/asr_words/` (three Clamor takes, one live Clamor run that stole its chorus before WI 2896,
  one German take) through the aligner's reconcile (no GPU, no venv). **`align_posthoc.py`** writes
  `<stem>.words.json` beside every timeline in the same format, so a live run can be replayed.
- **`manifest.py`** — the shot-list manifest schema (timeline → shots); the track's durable artifact.
  Carries the optional `loop` block (length, crossfade, search, blend_at) that makes a loop cut a
  re-render rather than a hand edit, and the optional **candidate layer** (WI 1175): per-shot and
  song candidate records (asset/recipe/scores/verdict/provenance) plus pick records, validated
  (chosen==asset, closed verdict set, the WI 1160 clip-next-to-its-own-still lint) while staying
  invisible to the renderer. **`test_manifest.py`** — 49 checks (`python3 test_manifest.py`).
- **`repick.py`** — the candidate layer's companion tool: `pick` promotes another *recorded*
  candidate (never regenerates; updates asset, flips verdicts, appends the superseded pick to
  history with the reason) and `audit` derives staleness (chosen candidates whose provenance no
  longer matches current upstream choices; exit 1 when any exist, so drivers can gate on it).
  **`test_repick.py`** — 26 checks (`python3 test_repick.py`).
- **`render.py`** — the pure renderer: manifest + assets → mp4 (workstation ffmpeg). With a `loop`
  block it emits the loop cut **alongside** the full cut; the full cut is never replaced.
- **`build_lobby.py`** — the WI 1004 skeleton driver (authors the manifest, gens assets, renders).
- **`interpolate.py`** — workstation ffmpeg `minterpolate` fps raise (WI 1019 smoothness fix).

## Licence

Prompt hygiene per [`../license-lane.md`](../license-lane.md) applies to every generator here.
