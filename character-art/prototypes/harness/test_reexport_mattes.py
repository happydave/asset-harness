#!/usr/bin/env python3
"""Tests for the matte re-export. Plain `python3 test_reexport_mattes.py`, no pytest, no server."""
import contextlib
import io
import os
import sys
import tempfile
from pathlib import Path

from PIL import Image

import provenance as P
import reexport_mattes as RX

FAILS = []
MAGENTA, WHITE = (200, 105, 190), (255, 255, 255)


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


def png(im) -> bytes:
    b = io.BytesIO()
    im.save(b, format="PNG")
    return b.getvalue()


def styled(ground, hollow=False) -> bytes:
    im = Image.new("RGB", (128, 224), ground)
    im.paste((200, 40, 40), (32, 40, 96, 200))
    if hollow:
        im.paste(ground, (36, 44, 92, 196))
    return png(im)


def root_with(td: Path, pictures: dict, key="") -> Path:
    rows = "".join(f'{cid},{cid},feature,"{cid}, simple background, white background",1,repose,roll20,{key}\n' for cid in pictures)
    (td / "cast.csv").write_text("id,display_name,identity_features,tags,seed,tier,targets,key\n" + rows, encoding="utf-8")
    root = td / "out"
    for cid, data in pictures.items():
        for path, body in ((P.master_path(root, cid), b"master " + cid.encode()),
                           (P.derivative_path(root, cid, "matte"), b"old matte")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        if data is not None:
            P.derivative_path(root, cid, "style").write_bytes(data)
    return root


def go(td: Path, root: Path):
    out, code = io.StringIO(), None
    with contextlib.redirect_stdout(out):
        try:
            code = RX.main(["--root", str(root), "--roster", str(td / "cast.csv"), "--scratch", str(td / "scratch")])
        except SystemExit as e:
            out.write(str(e))
    return code, out.getvalue()


def main():
    print("re-exporting mattes")
    with tempfile.TemporaryDirectory() as t:
        td = Path(t)
        root = root_with(td, {"onwhite": styled(WHITE), "hollow": styled(MAGENTA, True), "gone": None, "keyed": styled(MAGENTA)})
        code, said = go(td, root)

        def matte(cid):
            return P.derivative_path(root, cid, "matte")
        check("a white-ground style picture is refused, naming its ground, and its old matte is unchanged",
              matte("onwhite").read_bytes() == b"old matte" and "the ground is not magenta" in said, said[-300:])
        check("a figure cut away with the ground is refused, and its old matte is unchanged",
              matte("hollow").read_bytes() == b"old matte" and "is not a cut-out" in said, said[-300:])
        check("a character with no style picture is skipped", "no style derivative" in said
              and matte("gone").read_bytes() == b"old matte")
        with Image.open(matte("keyed")) as im:
            alpha = im.getchannel("A") if im.mode == "RGBA" else None
            check("a keyed one after them is cut out", alpha is not None and alpha.getpixel((10, 10)) == 0
                  and alpha.getpixel((64, 120)) == 255, im.mode)
        tokens = [p.name for p in root.rglob("*roll20*")]
        check("its tokens are exported, and nobody else's", len(tokens) == 1 and tokens[0].startswith("keyed"), tokens)
        check("the exit status says a character failed", code == 1, code)
        check("masters are untouched", all(P.master_path(root, c).read_bytes() == b"master " + c.encode()
                                           for c in ("onwhite", "hollow", "gone", "keyed")))

    with tempfile.TemporaryDirectory() as t:
        td = Path(t)
        root = root_with(td, {"keyed": styled(MAGENTA)})
        code, said = go(td, root)
        check("a run with no failure exits 0", code == 0, said[-300:])

    with tempfile.TemporaryDirectory() as t:
        td = Path(t)
        root = root_with(td, {"keyed": styled((75, 190, 105))}, key="green")
        code, said = go(td, root)
        check("a row's own key is the one cut", code == 0, said[-300:])
        root = root_with(td, {"keyed": styled(MAGENTA)}, key="mauve")
        P.derivative_path(root, "keyed", "matte").write_bytes(b"old matte")
        code, said = go(td, root)
        check("a row with an unknown key stops the run by name, writing nothing", code is None and "keyed: unknown key 'mauve'" in said
              and P.derivative_path(root, "keyed", "matte").read_bytes() == b"old matte", said[-300:])

    with tempfile.TemporaryDirectory() as t:
        td = Path(t)
        root = root_with(td, {"keyed": styled(MAGENTA)})
        kept = os.environ.get("CLIPTOOLS_PYTHON")
        os.environ["CLIPTOOLS_PYTHON"] = str(td / "nowhere")
        try:
            code, said = go(td, root)
        finally:
            os.environ.pop("CLIPTOOLS_PYTHON")
            if kept is not None:
                os.environ["CLIPTOOLS_PYTHON"] = kept
        check("without the keyer it stops, naming the setup, and writes nothing", code is None and "pip install -r" in said
              and P.derivative_path(root, "keyed", "matte").read_bytes() == b"old matte", said[-300:])

    print()
    if FAILS:
        print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
