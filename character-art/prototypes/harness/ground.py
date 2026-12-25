#!/usr/bin/env python3
"""The key-colour ground a character is painted on, and the cut-out made from it.

The roster's tags ask for a white ground, because they are the recipe of the images the cast was chosen from.
`prompt_for` swaps that phrase for the row's key at run time, so the roster stays as recorded. The cut-out is cliptools'
still keyer; no model takes part.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "2d" / "cliptools"))
from still_client import CutoutError, cut, require  # noqa: E402,F401

WHITE = "simple background, white background"
DEFAULT_KEY = "magenta"
TAGS = {
    "magenta": "simple background, magenta background, flat color background",
    "green": "simple background, green background, green screen, chroma key",
    "blue": "simple background, blue background, blue screen, chroma key",
}


def key_of(ch) -> str:
    return ch.key or DEFAULT_KEY


def problem(ch) -> str | None:
    """Why this row cannot be painted on a key colour, or None. Pure."""
    if key_of(ch) not in TAGS:
        return f"unknown key {ch.key!r} (expected one of {', '.join(sorted(TAGS))})"
    if ch.tags.count(WHITE) != 1:
        return f"its tags must hold {WHITE!r} once, to be swapped for the key's ground; they hold it {ch.tags.count(WHITE)} times"
    return None


def prompt_for(ch) -> str:
    """The row's tags with the white ground swapped for its key's."""
    why = problem(ch)
    if why:
        raise ValueError(f"{ch.id}: {why}")
    return ch.tags.replace(WHITE, TAGS[key_of(ch)])


def refuse_bad_rows(characters) -> None:
    """Stop, naming each row that cannot be painted on a key colour, before anything is queued."""
    bad = [f"{c.id}: {problem(c)}" for c in characters if problem(c)]
    if bad:
        raise SystemExit("roster: " + "; ".join(bad))
