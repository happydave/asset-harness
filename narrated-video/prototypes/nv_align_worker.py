#!/usr/bin/env python3
"""Force-align known text to takes with WhisperX's wav2vec2 aligner. Runs in music-video/.venv.

    music-video/.venv/bin/python nv_align_worker.py <request.json>

The request lists jobs, each an audio file and its spans (known text with a start and end in seconds).
No transcription happens: each span's text is handed to the aligner as the segment, so the words come
back exactly as written, one per whitespace token. The worker prints, per job, the raw word list in
order; mapping and confidence belong to nv_align.py.
"""
import json
import sys
from pathlib import Path

import whisperx


def main() -> None:
    req = json.loads(Path(sys.argv[1]).read_text())
    model, meta = whisperx.load_align_model(language_code="en", device="cpu")
    results = []
    for job in req["jobs"]:
        audio = whisperx.load_audio(job["audio"])
        segs = [{"text": s["text"], "start": s["start"], "end": s["end"]} for s in job["spans"]]
        res = whisperx.align(segs, model, meta, audio, "cpu", return_char_alignments=False)
        results.append([{k: w[k] for k in ("word", "start", "end", "score") if k in w}
                        for w in res["word_segments"]])
    print(json.dumps({"results": results}))


if __name__ == "__main__":
    main()
