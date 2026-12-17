# ASR word-list fixtures (WI 1277)

The words WhisperX recognised on three Clamor *Hold the Line* takes, and on one German take (below).
`test_align_replay.py` replays them through `align_posthoc.reconcile` against the song's sheet,
without a GPU or the track venv. The repeatable list, last below, is the exception to this paragraph:
other suites read it, and it was made with `--shifts 0`.
They are tool output. Do not hand-edit them: regenerate them with the command below. Since WI 2896
the aligner separates with `--shifts 0`, so a regeneration today gives the repeatable recognition,
not the random-shift draw these lists froze.
A live alignment filed as a defect attaches its `<stem>.words.json`, and that file joins this folder
when the defect is fixed (the live lists below). Since WI 2896 the aligner runs Demucs
with `--shifts 0` and records `demucs_shifts` in the file; a file without that key was separated with
Demucs's default random time shift, so its words are one draw of several.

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

## The German list (WI 2866)

| Fixture | Audio | Audio SHA-256 | Words |
|---|---|---|---|
| `namen_im_stein_4613_de.words.json` | `outputs/aldmark/aldmark_namen_im_stein/aldmark_namen_im_stein_seed4613.flac` (*Namen im Stein*, the owner's pick, aldmark WI 2461) | `bb8a749f3a42e2453e078b5fe8a03f2ddfd72e0eb8fa84d41d61c59c9af70c00` | 157 |

This list differs from the English ones: it stores each word's **raw text** (`word`, `start`, `end`)
rather than its token. A change to `normalize` can therefore be tested on the heard side too. The
replay passes each word through `align_posthoc.word_token`, as `transcribe` does.

Since WI 2891 the aligner writes this format beside every timeline, as `<stem>.words.json`, with
more provenance keys (`compute_type`, `device`, `route`, `min_match`, `lyrics`, `versions`). A live
run's file can therefore be added here as it stands, with a row for its audio hash, and replayed with
`align_posthoc.replay`.

The sheet it replays against, `namen_im_stein.lyrics.txt`, is a copy of the `lyrics` in
`outputs/aldmark/briefs/aldmark_namen_im_stein.brief.json`. That brief is git-ignored.

- **Date and host:** 2026-12-01, on `ai`'s CPU, in the track venv, with `HF_HUB_OFFLINE=1`. The
  versions are the same as above. The run took 55 s.
- **Models:**
  - `Systran/faster-whisper-small`, snapshot `536b0662742c02347bc0e980a01041f333bce120`
  - the German align model `wav2vec2_voxpopuli_base_10k_asr_de.pt` (torch hub cache)
  - `adefossez/HTDemucs` and WhisperX's VAD, as above
- **Settings:** Demucs `htdemucs` two-stem vocals, then WhisperX `small`, `int8`, language `de`, on
  CPU.
- **Command,** from `prototypes/outputs/wi2866/`:

  ```
  HF_HUB_OFFLINE=1 ../../../.venv/bin/python -B dump_raw_words.py <audio> <out>.words.json de small
  ```

  The script, `outputs/wi2866/dump_raw_words.py`, is git-ignored, so it is copied here:

  ```python
  """Recognised words with their raw text, for one take, by align_posthoc's own steps (WI 2866)."""
  import json, sys, time
  from pathlib import Path
  sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
  import align_posthoc as ap
  import whisperx
  audio, out, language, model_name = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
  t0 = time.time()
  stem = ap.separate_vocals(audio, out.parent / "work", "cpu")
  a = whisperx.load_audio(str(stem))
  result = whisperx.load_model(model_name, "cpu", compute_type="int8", language=language).transcribe(a, batch_size=8)
  align_model, meta = whisperx.load_align_model(language_code=language, device="cpu")
  aligned = whisperx.align(result["segments"], align_model, meta, a, "cpu", return_char_alignments=False)
  words = [{"word": w["word"], "start": float(w["start"]), "end": float(w["end"])}
           for seg in aligned.get("segments", []) for w in seg.get("words", [])
           if w.get("start") is not None and w.get("end") is not None]
  out.write_text(json.dumps({"audio": audio.name, "duration": ap.probe_duration(audio), "language": language,
                             "model": model_name, "words": words}, ensure_ascii=False, indent=1) + "\n")
  print(f"{audio.name}: {len(words)} words in {time.time()-t0:.0f}s -> {out}")
  ```

## The live list (WI 2896)

| Fixture | Audio | Audio SHA-256 | Words |
|---|---|---|---|
| `clamor_seed702_live93.words.json` | `outputs/runs/clamor_hold_the_line/song/clamor_hold_the_line_seed702.flac` (the WI 1180 run's machine pick, as above) | `2dd08eef3fa17969fc3cd4333bfa27e57e81ff9e33feb3fcfa6b443b73eb2900` | 93 |

This is the first fixture the aligner wrote itself, in the format above, with its own provenance keys.
WI 2891's live run wrote it on 2026-12-01, on `ai`'s CPU in the track venv with `HF_HUB_OFFLINE=1`.
That run used the versions in its `versions` key (whisperx 3.8.6, faster-whisper 1.2.1, demucs 4.1.0,
torch 2.8.0) and asset-harness `8791b37`'s aligner. The command, from `prototypes/`:

```
HF_HUB_OFFLINE=1 ../.venv/bin/python -B align_posthoc.py --audio outputs/runs/clamor_hold_the_line/song/clamor_hold_the_line_seed702.flac --lyrics outputs/runs/clamor_hold_the_line/clamor_hold_the_line.lyrics.txt --out outputs/scratch2891/live702
```

On this list today's `reconcile` steals chorus 1: it binds the sheet's first chorus to the second
heard chorus at 55–70 s, and squeezes lines 8–15 into the tail (8/16). This is the September failure
WI 1277 could not reproduce. The words file has no `demucs_shifts` key, because it was written while
Demucs applied its default random time shift. The same audio gave 93, 94, 116 and 125 words on
different runs (WI 2896's measurement).

## The repeatable list (WI 3200)

| Fixture | Audio | Audio SHA-256 | Words |
|---|---|---|---|
| `clamor_seed702_shifts0.words.json` | `outputs/runs/clamor_hold_the_line/song/clamor_hold_the_line_seed702.flac` (the WI 1180 run's machine pick, as above) | `2dd08eef3fa17969fc3cd4333bfa27e57e81ff9e33feb3fcfa6b443b73eb2900` | 103 |

The same take, separated with `--shifts 0` (`demucs_shifts` is 0 in the file). Four runs that day gave
identical words. WI 2896 wrote this one on 2026-12-02, on `ai`'s CPU, by running
`select_song.check_structure` over the WI 1180 run's record, with the aligner that was then committed as
asset-harness `fc0bc79`. The fixture is a byte copy of that output.

On this list the two choruses agree to 0.12 s, so the sheet-departure veto does not fire, and all four
lines of verse 2 are low. On the 116- and 93-word lists of the same take both are true at once: the
departure fires and verse 2 is low. `test_timeline.py` and `test_select_song.py` read this list.
