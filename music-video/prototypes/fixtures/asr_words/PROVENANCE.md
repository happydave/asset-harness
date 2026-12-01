# ASR word-list fixtures (WI 1277)

The words WhisperX recognised on three Clamor *Hold the Line* takes. `test_align_replay.py` replays
them through `align_posthoc.reconcile` against the song's sheet, without a GPU or the track venv.
They are tool output. Do not hand-edit them: regenerate them with the command below.

| Fixture | Audio | Audio SHA-256 | Words |
|---|---|---|---|
| `clamor_seed701_run.words.json` | `outputs/runs/clamor_hold_the_line/song/clamor_hold_the_line_seed701.flac` (the WI 1180 run's seed 701, its owner re-pick) | `5e2360a3c11b3a43ce3fe1dcd5e8638cc15d7262f8516e4cdc12d84e443df228` | 103 |
| `clamor_seed702_run.words.json` | `outputs/runs/clamor_hold_the_line/song/clamor_hold_the_line_seed702.flac` (the WI 1180 run's machine pick) | `2dd08eef3fa17969fc3cd4333bfa27e57e81ff9e33feb3fcfa6b443b73eb2900` | 116 |
| `clamor_seed701_wi1001.words.json` | `outputs/clamor_hold_the_line_seed701.flac` (WI 1001's earlier generation of seed 701) | `34cf589650743cf4e666b79aa4172613c284e901916237eb8514fc91b176ec67` | 133 |

Paths are relative to `prototypes/`. The audio files are git-ignored and stay on `ai`.

The sheet they replay against is the `lyrics` of `inputs/clamor_hold_the_line.song.json`. It is
byte-identical to both runs' `.lyrics.txt`.

## How they were made

- **Date and host:** 2026-12-01, on `ai`'s CPU, in the track venv (`music-video/.venv`).
- **Versions:** whisperx 3.8.6, demucs 4.1.0, torch 2.8.0+cu128, faster-whisper 1.2.1.
- **Models**, all from the local cache, with no download:
  - `Systran/faster-whisper-small.en`, snapshot `d1d751a5f8271d482d14ca55d9e2deeebbae577f`
  - `adefossez/HTDemucs`, snapshot `cbc8a9b1a87023b7fd74e7b3412e6321c0eab003`
  - the English align model `wav2vec2_fairseq_base_ls960_asr_ls960.pth` (torch hub cache)
  - WhisperX's bundled VAD, `whisperx/assets/pytorch_model.bin`
- **Settings:** the driver's. Demucs `htdemucs` two-stem vocals, then WhisperX `small.en`, `int8`,
  language `en`, CPU.
- **Command,** from `prototypes/outputs/wi1277/`:

  ```
  ../../../.venv/bin/python -B dump_words.py <audio> <out>.words.json
  ```

  This is the script, `outputs/wi1277/dump_words.py`, which is git-ignored, so it is copied here:

  ```python
  """Regenerate the recognised word list for one take with align_posthoc's own steps (WI 1277)."""
  import json, sys, time
  from pathlib import Path
  sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
  import align_posthoc as ap
  audio, out = Path(sys.argv[1]), Path(sys.argv[2])
  work = out.parent / "work"
  t0 = time.time()
  stem = ap.separate_vocals(audio, work, "cpu")
  words = ap.transcribe(stem, "cpu", "small.en", "int8")
  out.write_text(json.dumps({"audio": audio.name, "duration": ap.probe_duration(audio), "words": words}, indent=1) + "\n")
  print(f"{audio.name}: {len(words)} words in {time.time()-t0:.0f}s -> {out}")
  ```

- **The `align_posthoc` code each list ran against:**
  - The two run takes ran on asset-harness `4f3819a`'s `align_posthoc`. Their log is
    `outputs/wi1277/regen.log`: 103 and 116 words, 27 s each.
  - WI 1001's file ran later, on WI 2462's tree. Its `transcribe` defaults to language `en`, so it
    makes the same calls. That run is not in `regen.log`: its count, 133, is read from the file.
- **Determinism:** WhisperX on CPU is not guaranteed to repeat its word list exactly on a rerun. The
  fixtures freeze one run. On 2026-09-02 the 702 take gave 95 words, against 116 here.
