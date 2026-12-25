#!/usr/bin/env python3
"""Re-run the matte stage and token export over an existing run root. Repair, not generation.

A run's mattes and tokens can need making again when its pictures do not: WI 1636's were alpha-inverted. Regenerating the
cast for that would cost every GPU stage again and produce *different* masters, which the provenance rule exists to prevent
and `provenance.may_write` would refuse anyway.

So this reads each character's existing `style` derivative -- the matte stage's real input -- and redoes only the tail, on
this machine and without a server:

    style.png -> key-colour cut-out -> tokens

    python3 reexport_mattes.py --root ~/wi1611/out_final --roster ../../roster/cast.csv

A `style` picture that is not on the row's key colour is refused and that character's files are left as they are. The
runs made before WI 3626 are on white, so they are refused.

Masters are never opened for writing. The master digests are recorded before and after and
compared, because an invariant that is only argued is an invariant that is only hoped for.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

import chain
import ground
import provenance as P
import roster as R
import tokens as T


def master_digests(root: Path, ids) -> dict[str, str]:
    out = {}
    for cid in ids:
        p = P.master_path(root, cid)
        if p.exists():
            out[cid] = chain.digest(p.read_bytes())
    return out


def reexport(ch, *, root: Path, scratch: Path) -> dict:
    style = P.derivative_path(root, ch.id, "style")
    if not style.exists():
        return {"id": ch.id, "skipped": f"no style derivative at {style}"}

    work = scratch / ch.id
    work.mkdir(parents=True, exist_ok=True)
    out = work / f"{ch.id}_matte.png"
    try:
        report = ground.cut(style, out, ground.key_of(ch))
    except ground.CutoutError as e:
        return {"id": ch.id, "failed": str(e)}

    data = out.read_bytes()
    if not chain.figure_is_opaque(data):
        # Refusing here rather than writing means a re-export that went the wrong way cannot quietly replace bad
        # artifacts with bad artifacts.
        return {"id": ch.id, "failed": f"re-exported matte is not a cut-out -- {chain.explain_alpha(data)}"}

    dest = P.derivative_path(root, ch.id, "matte")
    P.write_guarded(dest, "matte", data)

    written = {}
    if ch.targets:
        with Image.open(dest) as im:
            written = T.export(im, root, ch.id, ch.targets)
    return {"id": ch.id, "matte": str(dest), "polarity": "figure-opaque", "cutout": report,
            "tokens": {k: str(v) for k, v in written.items()}}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="an existing run root, with masters/ and derivatives/")
    ap.add_argument("--roster", required=True)
    ap.add_argument("--scratch", default="/tmp/wi1636")
    a = ap.parse_args(argv)

    root, scratch = Path(a.root), Path(a.scratch)
    cast = R.load(a.roster).deliverable
    ground.refuse_bad_rows(cast)
    try:
        ground.require()
    except ground.CutoutError as e:
        raise SystemExit(str(e))
    scratch.mkdir(parents=True, exist_ok=True)

    before = master_digests(root, [c.id for c in cast])
    print(f"masters before: {json.dumps(before, indent=2)}")

    results = []
    for ch in cast:
        print(f"\n=== {ch.id} ===")
        r = reexport(ch, root=root, scratch=scratch)
        why = r.get("skipped") or (f"FAILED: {r['failed']}" if "failed" in r else r["polarity"])
        print(f"  {why}; {len(r.get('tokens', {}))} tokens")
        results.append(r)

    after = master_digests(root, [c.id for c in cast])
    if before != after:
        raise SystemExit(f"MASTERS CHANGED -- before {before} after {after}")
    print(f"\nmasters unchanged ({len(after)} checked)")
    print(json.dumps(results, indent=2))
    return 1 if any("failed" in r for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
