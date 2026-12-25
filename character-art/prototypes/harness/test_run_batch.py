#!/usr/bin/env python3
"""Tests for the driver, run without ComfyUI. Plain `python3 test_run_batch.py`, no pytest.

A fake runner stands in for the ComfyUI round trip: it reads each graph to see which stage it is
and writes the PNGs that stage would have saved, named as ComfyUI names them. What it writes is
configurable per stage, so the detail-stage verdicts, the re-run and the failure paths are all
driven from here (WI 1732).
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from pathlib import Path

from PIL import Image
from PIL.PngImagePlugin import PngInfo

import chain
import ground
import provenance as P
import run_batch as RB

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {name}" + (f" {detail}" if not cond else ""))
    if not cond:
        FAILS.append(name)


def png(im: Image.Image, text: str | None = None) -> bytes:
    b = io.BytesIO()
    info = None
    if text is not None:
        info = PngInfo(); info.add_text("prompt", text)
    im.save(b, format="PNG", pnginfo=info)
    return b.getvalue()


PAINTED = {"magenta": (200, 105, 190), "green": (75, 190, 105), "blue": (70, 100, 205), "white": (255, 255, 255)}


def ground_in(prompt: str) -> str:
    """The ground a prompt asks for."""
    return next((k for k, tags in ground.TAGS.items() if tags in prompt), "white")


def positive_of(graph) -> str | None:
    """The positive prompt of a graph that has one."""
    for n in graph.values():
        if isinstance(n["inputs"].get("positive"), list):
            return graph[str(n["inputs"]["positive"][0])]["inputs"]["text"]
    return None


class FakeComfy:
    """Writes what each stage's graph would have saved, on the ground its prompt asks for. `face` and `hand` take
    ("changed"|"inert", detected: bool); `master_seed` overrides the seed the master claims; `paint` and `restyle` map a
    character to the ground its master, or its styled picture, comes out on instead; `hollow` names one whose styled
    figure is only an outline."""

    def __init__(self, *, face=("changed", True), hand=("changed", True), master_seed=None,
                 master_negative=None, paint=None, restyle=None, hollow=None):
        self.face, self.hand, self.master_seed = face, hand, master_seed
        self.master_negative = master_negative
        self.paint, self.restyle, self.hollow = paint or {}, restyle or {}, hollow
        self.graphs: list[tuple[str, dict]] = []
        self.calls: list[str] = []
        self.generated_negative = None

    def __call__(self, server, graph, label, work: Path) -> list[Path]:
        work.mkdir(parents=True, exist_ok=True)
        kinds = {n["class_type"] for n in graph.values()}
        saves = [n for n in graph.values() if n["class_type"] == "SaveImage"]
        prefix = Path(saves[0]["inputs"]["filename_prefix"]).name
        cid = label.split(":")[0]
        self.graphs.append((label, graph))
        ground_name = self.paint.get(cid) or ground_in(positive_of(graph) or "")
        base = Image.new("RGB", (64, 112), PAINTED[ground_name])
        base.paste((200, 40, 40), (16, 20, 48, 100))
        out: list[Path] = []

        def save(name: str, data: bytes):
            p = work / name; p.write_bytes(data); out.append(p)

        if "EmptyLatentImage" in kinds:
            self.calls.append("generate")
            ks = next(n for n in graph.values() if n["class_type"] == "KSampler")
            seed = self.master_seed if self.master_seed is not None else ks["inputs"]["seed"]
            # A graph shaped like ComfyUI's own: the KSampler's positive names the prompt node.
            neg = graph[str(ks["inputs"]["negative"][0])]["inputs"]["text"]
            self.generated_negative = neg
            if self.master_negative is not None:
                neg = self.master_negative
            emb = {"3": {"class_type": "CLIPTextEncode",
                         "inputs": {"text": graph[str(ks["inputs"]["positive"][0])]["inputs"]["text"]}},
                   "4": {"class_type": "CLIPTextEncode", "inputs": {"text": neg}},
                   "6": {"class_type": "KSampler", "inputs": {"seed": seed, "positive": ["3", 0],
                                                             "negative": ["4", 0]}}}
            save(f"{prefix}_00001_.png", png(base, json.dumps(emb)))
        elif "UpscaleModelLoader" in kinds:
            self.calls.append("upscale")
            save(f"{prefix}_00001_.png", png(self._current_input(graph).resize((128, 224), Image.NEAREST), "{}"))
        elif "FaceDetailer" in kinds:
            det = next(n for n in graph.values() if n["class_type"] == "UltralyticsDetectorProvider")
            which = "face" if det["inputs"]["model_name"] == chain.FACE_DETECTOR else "hand"
            self.calls.append(which)
            mode, detected = getattr(self, which)
            cur = self._current_input(graph)
            img = cur.copy()
            if mode == "changed":
                # A different pixel per stage: the hand pass runs on the face pass's output, so
                # touching the same pixel again would change nothing.
                img.putpixel((3, 3) if which == "face" else (4, 4), (1, 2, 3))
            save(f"{prefix}_00001_.png", png(img, '{"stage": "%s"}' % which))
            mask = Image.new("RGB", cur.size, (0, 0, 0))
            if detected:
                mask.paste((255, 255, 255), (20, 20, 40, 40))
            mask_prefix = next(n["inputs"]["filename_prefix"] for n in saves
                               if n["inputs"]["filename_prefix"].endswith(chain.MASK_SUFFIX))
            save(f"{Path(mask_prefix).name}_00001_.png", png(mask, "{}"))
        elif "VAEEncode" in kinds:
            self.calls.append("style")
            img = self._current_input(graph).copy(); img.putpixel((5, 5), (7, 7, 7))
            if cid in self.restyle:
                old, new = img.getpixel((0, 0)), PAINTED[self.restyle[cid]]
                img.putdata([new if p == old else p for p in img.getdata()])
            if cid == self.hollow:
                img.paste(img.getpixel((0, 0)), (36, 44, 92, 196))
            save(f"{prefix}_00001_.png", png(img, "{}"))
        else:
            raise AssertionError(f"fake runner does not know this graph: {sorted(kinds)}")
        return out

    def _current_input(self, graph) -> Image.Image:
        name = next(n for n in graph.values() if n["class_type"] == "LoadImage")["inputs"]["image"]
        return Image.open(self.input_dir / name).copy()


def roster_csv(path: Path):
    path.write_text(
        "id,display_name,identity_features,tags,seed,tier,targets\n"
        "orc,Grum,tusk pair;green skin,\"1boy, half-orc, tusks, simple background, white background, even lighting\",202,repose,roll20;foundry_rings\n"
        "elf,Lira,pointed ears,\"1girl, elf, pointed ears, simple background, white background\",303,repose,roll20\n",
        encoding="utf-8")


def run(td: Path, fake: FakeComfy, only=None):
    root, inp, scratch = td / "out", td / "input", td / "scratch"
    fake.input_dir = inp
    argv = ["--roster", str(td / "cast.csv"), "--root", str(root), "--input-dir", str(inp),
            "--scratch", str(scratch), "--server", "http://fake"]
    if only:
        argv += ["--only", only]
    fake.said = ""
    try:
        code = RB.main(argv, run=fake)
    except (SystemExit, Exception) as e:  # noqa: BLE001 - how a run ends is a result here, not the suite's end
        code, fake.said = f"{type(e).__name__}", str(e)
    return code, root


def records(root: Path, n=None):
    p = root / ("records.json" if n is None else f"records.{n}.json")
    if not p.exists():
        return {c: {"stages": [{}], "tokens": {}} for c in ("orc", "elf")}, p
    return json.loads(p.read_text(encoding="utf-8")), p


def main():
    print("driver, with a fake ComfyUI")

    # --- a first run, every detail pass firing --------------------------------------------------
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        code, root = run(td, FakeComfy())
        rec, path = records(root)
        check("happy path exits 0", code == 0, code)
        check("records.json is written at the plain path", path.name == "records.json")
        face = next(s for s in rec["orc"]["stages"] if s["stage"] == "face")
        check("a firing detail stage is recorded as pass with detected and pixels_changed",
              face["outcome"] == "pass" and face["detected"] is True and face["pixels_changed"] is True, face)
        check("the record no longer carries the old `changed` key",
              all("changed" not in s for s in rec["orc"]["stages"]))
        check("the hand stage carries a verdict too (Invariant 3)",
              next(s for s in rec["orc"]["stages"] if s["stage"] == "hand")["outcome"] == "pass")
        check("first-run derivatives are at plain paths",
              all(".2." not in s["path"] for s in rec["orc"]["stages"]))
        check("tokens exported", set(rec["orc"]["tokens"]) == {"roll20", "foundry_rings"}, rec["orc"]["tokens"])
        check("master not reused on a first run", rec["orc"]["master_reused"] is False)

    # --- B9: the detector found nothing --------------------------------------------------------
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        fake = FakeComfy(face=("inert", False))
        code, root = run(td, fake)
        rec, _ = records(root)
        face = next(s for s in rec["orc"]["stages"] if s["stage"] == "face")
        check("B9: unchanged pixels + zero mask -> skip", face["outcome"] == "skip", face)
        check("B9: detected is False on the record", face["detected"] is False)
        check("B9: the skip is not a failure -- run continues to tokens", "failed" not in rec["orc"]
              and rec["orc"]["tokens"], rec["orc"].get("failed"))
        check("B9: the skipped stage's derivative is still written", Path(face["path"]).exists())
        check("B9: exit 0", code == 0, code)

    # --- B10: the inert detector -------------------------------------------------------------
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        fake = FakeComfy(face=("inert", True))
        code, root = run(td, fake)
        rec, _ = records(root)
        check("B10: unchanged pixels + non-zero mask -> the character fails naming inertness",
              "inert" in rec["orc"].get("failed", ""), rec["orc"].get("failed"))
        face = next(s for s in rec["orc"]["stages"] if s["stage"] == "face")
        check("B10: the stage entry carries outcome fail and the reason", face["outcome"] == "fail"
              and "inert" in face["reason"])
        check("B10: no derivative written for the failed stage", "path" not in face)
        check("B10: the batch continued to the next character",
              "elf" in rec and "failed" in rec["elf"], list(rec))
        check("B10: exit 1", code == 1, code)

    # --- B11: the hand stage is held to the same rule ----------------------------------------
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        fake = FakeComfy(hand=("inert", True))
        code, root = run(td, fake, only="orc")
        rec, _ = records(root)
        hand = next(s for s in rec["orc"]["stages"] if s["stage"] == "hand")
        check("B11: an inert hand pass fails the same way", hand["outcome"] == "fail"
              and "hand -- " in rec["orc"].get("failed", ""), rec["orc"].get("failed"))
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        code, root = run(td, FakeComfy(hand=("inert", False)), only="orc")
        rec, _ = records(root)
        hand = next(s for s in rec["orc"]["stages"] if s["stage"] == "hand")
        check("B11: a hand that found nothing is a skip, not a failure (hands out of frame)",
              hand["outcome"] == "skip" and code == 0, (hand, code))

    # --- C13: the re-run --------------------------------------------------------------------
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        code1, root = run(td, FakeComfy(), only="orc")
        master = P.master_path(root, "orc"); before = master.read_bytes()
        fake2 = FakeComfy()
        code2, _ = run(td, fake2, only="orc")
        check("C13: re-run exits 0", code2 == 0, code2)
        check("C13: the master's bytes are unchanged", master.read_bytes() == before)
        check("C13: generate was not called again", "generate" not in fake2.calls, fake2.calls)
        path2 = root / "records.2.json"
        check("C13: records go to records.2.json", path2.exists(), sorted(p.name for p in root.glob("records*")))
        rec2 = json.loads(path2.read_text(encoding="utf-8")) if path2.exists() else {"orc": {}}
        orc2 = rec2["orc"]
        check("C13: master_reused recorded, provenance carried",
              orc2.get("master_reused") is True and (orc2.get("master_provenance") or {}).get("seed") == 202,
              orc2.get("master_provenance"))
        check("C13: every derivative lands on a .2. path",
              bool(orc2.get("stages")) and all(".2." in s["path"] for s in orc2["stages"]),
              [s.get("path") for s in orc2.get("stages", [])])
        check("C13: tokens land on .2. paths",
              bool(orc2.get("tokens")) and all(".2." in p for p in orc2["tokens"].values()), orc2.get("tokens"))
        rec1, _ = records(root)
        check("C13: the first run's derivatives still exist with their recorded digests",
              all(chain.digest(Path(s["path"]).read_bytes()) == s["sha"] for s in rec1["orc"]["stages"]))

    # --- C14: a master made from a different seed ---------------------------------------------
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        code1, root = run(td, FakeComfy(master_seed=999), only="orc")
        master = P.master_path(root, "orc"); before = master.read_bytes()
        code2, _ = run(td, FakeComfy(), only="orc")
        path2 = root / "records.2.json"
        rec2 = json.loads(path2.read_text(encoding="utf-8")) if path2.exists() else {"orc": {}}
        check("C14: the character fails naming both seeds",
              "999" in rec2["orc"].get("failed", "") and "202" in rec2["orc"].get("failed", ""),
              rec2["orc"].get("failed"))
        check("C14: the master is untouched", master.read_bytes() == before)
        check("C14: records still written", path2.exists())
        check("C14: exit 1", code2 == 1, code2)

    # --- WI 1642: the negative is part of the regeneration key ----------------------------------
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        fake = FakeComfy()
        run(td, fake, only="orc")
        check("1642: a row with no negative generates with the harness default",
              fake.generated_negative == chain.NEG, fake.generated_negative)
    with tempfile.TemporaryDirectory() as t:
        td = Path(t)
        (td / "cast.csv").write_text(
            "id,display_name,identity_features,tags,negative,seed,tier,targets\n"
            "orc,Grum,tusk pair,\"1boy, half-orc, tusks, simple background, white background\",\"cape, cloak\",202,repose,roll20\n",
            encoding="utf-8")
        fake = FakeComfy()
        run(td, fake)
        check("1642: a row's negative reaches the master graph", fake.generated_negative == "cape, cloak",
              fake.generated_negative)
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        run(td, FakeComfy(master_negative="an older negative"), only="orc")
        master = P.master_path(root := td / "out", "orc"); before = master.read_bytes()
        code2, _ = run(td, FakeComfy(), only="orc")
        path2 = root / "records.2.json"
        rec2 = json.loads(path2.read_text(encoding="utf-8")) if path2.exists() else {"orc": {}}
        failed = rec2["orc"].get("failed", "")
        check("1642: a master made with a different negative is refused, naming both",
              "negative" in failed and "an older negative" in failed and "worst quality" in failed, failed)
        check("1642: the refused master is untouched", master.read_bytes() == before)
        check("1642: exit 1", code2 == 1, code2)

    # --- C15: the guard refuses mid-character ---------------------------------------------------
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        real = RB.P.write_guarded

        def refusing(dest, role, payload):
            if role == "style":
                raise PermissionError("refused: test-injected refusal on the style derivative")
            return real(dest, role, payload)
        RB.P.write_guarded = refusing
        escaped = None
        try:
            code, root = run(td, FakeComfy(), only="orc")
        except PermissionError as e:
            escaped, code, root = e, None, td / "out"
        finally:
            RB.P.write_guarded = real
        check("C15: the refusal does not escape the driver", escaped is None, repr(escaped))
        path = root / "records.json"
        rec = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"orc": {}}
        check("C15: a PermissionError is recorded against the character",
              "refused" in rec["orc"].get("failed", ""), rec["orc"].get("failed"))
        check("C15: records.json exists", path.exists())
        check("C15: exit 1", code == 1, code)

    # --- the key-colour ground and the local cut-out ---------------------------------------------
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        fake = FakeComfy()
        code, root = run(td, fake)
        rec, _ = records(root)
        kinds = {n["class_type"] for _, g in fake.graphs for n in g.values()}
        check("3626 C1: the batch reaches tokens and no graph it sent removes a background",
              code == 0 and rec["orc"]["tokens"] and rec["elf"]["tokens"]
              and not any("Background" in k for k in kinds), sorted(kinds))
        asked = {label: positive_of(g) for label, g in fake.graphs if positive_of(g)}
        want = {"orc": f"1boy, half-orc, tusks, {ground.TAGS['magenta']}, even lighting",
                "elf": f"1girl, elf, pointed ears, {ground.TAGS['magenta']}"}
        check("3626 C2, C7: the master, detail and style prompts all ask for magenta when the row names no key",
              len(asked) == 8 and all(p == want[label.split(":")[0]] for label, p in asked.items()), asked)
        matte = rec["orc"]["stages"][-1]
        cut = Image.open(matte["path"])
        a = cut.getchannel("A")
        check("3626: the matte is the styled picture cut out: clear ground, opaque figure, its size kept",
              cut.mode == "RGBA" and cut.size == (128, 224) and a.getpixel((20, 200)) == 0
              and a.getpixel((64, 120)) == 255 and cut.getpixel((64, 120))[:3] == (200, 40, 40),
              (cut.mode, cut.size, a.getpixel((20, 200)), cut.getpixel((64, 120))))
        with Image.open(rec["orc"]["tokens"]["roll20"]) as im:
            left = sum(1 for *c, a in im.convert("RGBA").getdata() if a > 127 and tuple(c) == PAINTED["magenta"])
            check("3626: a token is made from the matte: no ground is left in it", left == 0, left)
        check("3626: the matte's record names its key and what the keyer measured",
              matte["stage"] == "matte" and matte["key"] == "magenta" and matte.get("cutout", {}).get("key") == "magenta"
              and matte["pixels_changed"] is True and matte["sha"] == chain.digest(Path(matte["path"]).read_bytes()), matte)

    keyed = ("id,display_name,identity_features,tags,seed,tier,targets,key\n"
             "orc,Grum,tusk pair,\"half-orc, simple background, white background\",202,repose,roll20,{orc}\n"
             "elf,Lira,ears,\"{elf}\",303,repose,roll20,\n")
    fine = "elf, simple background, white background"
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); (td / "cast.csv").write_text(keyed.format(orc="green", elf=fine), encoding="utf-8")
        fake = FakeComfy()
        code, root = run(td, fake)
        rec, _ = records(root)
        check("3626 C7: a row's key is its ground and its cut, and an empty one is magenta", code == 0
              and [rec[c]["stages"][-1].get("key") for c in ("orc", "elf")] == ["green", "magenta"]
              and all((ground.TAGS["green"] in positive_of(g)) == label.startswith("orc")
                      for label, g in fake.graphs if positive_of(g)), code)
    for what, text, needle in (
            ("an unknown key", keyed.format(orc="mauve", elf=fine), "orc: unknown key 'mauve'"),
            ("tags without the white ground", keyed.format(orc="", elf="elf, in a forest"), "elf: its tags must hold"),
            ("tags that hold it twice", keyed.format(orc="", elf=f"{fine}, {ground.WHITE}"), "2 times")):
        with tempfile.TemporaryDirectory() as t:
            td = Path(t); (td / "cast.csv").write_text(text, encoding="utf-8")
            fake = FakeComfy()
            code, _ = run(td, fake)
            check(f"3626 C7: {what} is refused by the row's name with nothing queued", code == "SystemExit"
                  and needle in fake.said and not fake.graphs, (code, fake.said, len(fake.graphs)))
    with tempfile.TemporaryDirectory() as t:
        td = Path(t)
        (td / "cast.csv").write_text(keyed.format(orc="mauve", elf=fine), encoding="utf-8")
        code, _ = run(td, FakeComfy(), only="elf")
        check("3626 C7: a bad row outside --only does not stop the run", code == 0, code)

    # An existing master on a white ground, with and without its recipe.
    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        white = Image.new("RGB", (64, 112), (255, 255, 255)); white.paste((200, 40, 40), (16, 20, 48, 100))
        row = "1boy, half-orc, tusks, simple background, white background, even lighting"
        emb = {"3": {"class_type": "CLIPTextEncode", "inputs": {"text": row}},
               "4": {"class_type": "CLIPTextEncode", "inputs": {"text": chain.NEG}},
               "6": {"class_type": "KSampler", "inputs": {"seed": 202, "positive": ["3", 0], "negative": ["4", 0]}}}
        for what, text, needle in (("with its recipe is refused naming the prompt", json.dumps(emb), "prompt: master"),
                                   ("without one is refused naming its ground", None, "the ground is not magenta")):
            root = td / "out"
            master = P.master_path(root, "orc"); master.parent.mkdir(parents=True, exist_ok=True)
            if master.exists():
                master.unlink()
            master.write_bytes(png(white, text)); before = master.read_bytes()
            for old in root.glob("records*"):
                old.unlink()
            fake = FakeComfy()
            code, _ = run(td, fake, only="orc")
            failed = records(root)[0]["orc"].get("failed", "")
            check(f"3626 C3: a white-ground master {what}, before any stage", code == 1 and needle in failed
                  and not fake.graphs and master.read_bytes() == before, (failed, fake.calls))

    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        fake = FakeComfy(paint={"orc": "white"})
        code, root = run(td, fake)
        rec, _ = records(root)
        check("3626 C4: a master painted off its key stops that character before the next stage, and the next one runs",
              code == 1 and "the ground is not magenta" in rec["orc"].get("failed", "")
              and [label for label, _ in fake.graphs if label.startswith("orc")] == ["orc:generate"]
              and rec["elf"]["tokens"], (rec["orc"].get("failed"), fake.calls))
        check("3626 C4: the refused master is kept to be looked at", P.master_path(root, "orc").exists())
    for what, kw, needle in (("whose styled picture lost its key", {"restyle": {"orc": "white"}}, "the ground is not magenta"),
                             ("whose figure was cut away with the ground", {"hollow": "orc"}, "not a figure-opaque cut-out")):
        with tempfile.TemporaryDirectory() as t:
            td = Path(t); roster_csv(td / "cast.csv")
            code, root = run(td, FakeComfy(**kw))
            rec, _ = records(root)
            last = rec["orc"]["stages"][-1]
            check(f"3626 C4: a character {what} fails at its matte, and the next one runs", code == 1
                  and needle in rec["orc"].get("failed", "") and last.get("stage") == "matte" and needle in last.get("error", "")
                  and "path" not in last and not P.derivative_path(root, "orc", "matte").exists()
                  and "tokens" not in rec["orc"] and rec["elf"]["tokens"], rec["orc"].get("failed"))

    with tempfile.TemporaryDirectory() as t:
        td = Path(t); roster_csv(td / "cast.csv")
        fake, kept = FakeComfy(), os.environ.get("CLIPTOOLS_PYTHON")
        os.environ["CLIPTOOLS_PYTHON"] = str(td / "nowhere")
        try:
            run(td, fake)
        finally:
            os.environ.pop("CLIPTOOLS_PYTHON")
            if kept is not None:
                os.environ["CLIPTOOLS_PYTHON"] = kept
        check("3626 S4: without the keyer the run stops before anything is queued, naming the setup",
              "pip install -r" in fake.said and not fake.graphs, fake.said)

    print()
    if FAILS:
        print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}"); return 1
    print("all checks passed"); return 0


if __name__ == "__main__":
    sys.exit(main())
