#!/usr/bin/env python3
"""align_posthoc.py with a chosen language: the aligner hard-codes English (`small.en`, language en).

Runs in the track venv. Everything after --lang is passed to align_posthoc unchanged; pass a
multilingual --model (small, not small.en) for a non-English song.

    music-video/.venv/bin/python align_lang.py --lang de --audio A --lyrics L --out O --model small
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import whisperx  # noqa: E402

lang = sys.argv[sys.argv.index("--lang") + 1]
i = sys.argv.index("--lang")
del sys.argv[i:i + 2]

_load_model, _load_align = whisperx.load_model, whisperx.load_align_model


def load_model(*a, **kw):
    kw["language"] = lang
    return _load_model(*a, **kw)


def load_align_model(*a, **kw):
    kw["language_code"] = lang
    return _load_align(*a, **kw)


whisperx.load_model, whisperx.load_align_model = load_model, load_align_model

import align_posthoc  # noqa: E402

align_posthoc.main()
