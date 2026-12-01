#!/usr/bin/env python3
"""Checks for generate_song's language handling. Plain `python3 test_generate_song.py`; no server.

The graph digests are pinned to the bytes `comfy_client.queue` sent before the song spec had a
`language`: a spec without one must still produce exactly those bytes.
"""
import copy
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_song as gs

FAILURES: list[str] = []


def check(label, cond, detail=""):
    print(f"{'ok  ' if cond else 'FAIL'} {label}{'' if cond else '  — ' + str(detail)}")
    if not cond:
        FAILURES.append(label)


SPEC = json.loads((Path(__file__).with_name("inputs") / "clamor_hold_the_line.song.json").read_text())
PREFIX = "asset_harness/mv_x"
PINNED = {"turbo": "6676b2954ea5fadd53d4679ecc6cba3b4804d6a6c43dceafc2604f6abde27fe7",
          "base": "c71293ac6b89b9c218b3af82adfcbbaaa11a117588be040fbe3d154754d99ffc"}


def digest(spec, ck):
    return hashlib.sha256(json.dumps(gs.build_graph(spec, 701, PREFIX, checkpoint=ck)).encode()).hexdigest()


check("fixture spec has no language", "language" not in SPEC)
for ck, want in PINNED.items():
    check(f"no language: {ck} graph bytes unchanged", digest(SPEC, ck) == want, digest(SPEC, ck))
    check(f"explicit en: {ck} graph bytes unchanged", digest({**SPEC, "language": "en"}, ck) == want)

de = gs.build_graph({**SPEC, "language": "de"}, 701, PREFIX)
check("de: node 5 carries language de", de["5"]["inputs"]["language"] == "de", de["5"]["inputs"]["language"])
back = copy.deepcopy(de)
back["5"]["inputs"]["language"] = "en"
check("de: the graph differs from today's in that one value only",
      json.dumps(back) == json.dumps(gs.build_graph(SPEC, 701, PREFIX)))

for bad in ("", "DE", "german", 7, None, "de-"):
    try:
        gs.build_graph({**SPEC, "language": bad}, 701, PREFIX)
        check(f"language {bad!r} refused", False)
    except ValueError as e:
        check(f"language {bad!r} refused, naming the value", repr(bad) in str(e), e)
for good in ("pt-br", "zh", "yue"):
    check(f"language {good!r} accepted", gs.spec_language({"language": good}) == good)
check("absent language resolves to en", gs.spec_language({}) == "en")

print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED: {FAILURES}")
    sys.exit(1)
print("all generate_song checks passed")
