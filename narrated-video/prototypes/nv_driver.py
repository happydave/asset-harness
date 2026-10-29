#!/usr/bin/env python3
"""The driver: run a script through every stage, resumably, recording where the run stands in run.json.

Stages, in order: preflight, narration, alignment, layout (manifest, capture sheet, SRT), bed, cards,
render. The bed stage generates each missing instrumental bed on ai2's ComfyUI; reserve ai2 with reeve
before a run that needs one (AGENTS.md).
A take is reused while its key (spoken text, voice settings, and an owner recording's sha256) is
unchanged; an alignment while its key (the take's bytes and the spans) is. Segments and sections are
reused by the renderer's own keys. So adding a capture re-renders only its section, and editing one
section's text re-voices only that section.

The voice and the aligner come through a tools object (as in music-video's run_brief), so a test can run
the whole driver without a model.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import time
import urllib.request
from pathlib import Path

import nv_align as A
import nv_captions as K
import nv_cards as C
import nv_layout as L
import nv_render as R
import nv_script as S
import nv_voices as V

class PreflightError(RuntimeError):
    """Something a stage needs is missing; nothing has run."""


ERRORS = (PreflightError, S.ScriptError, V.VoiceError, A.AlignError, L.LayoutError, C.CardError, R.RenderError,
          R.MV.RenderError, R.NM.MixError)


class Tools:
    """The model-backed stages. A test passes a subclass with its own `align` (and `preflight`)."""

    def preflight(self, sc: S.Script) -> list[str]:
        problems = []
        if sc.voice["backend"] == "kokoro-local" and not V.KOKORO_PY.exists():
            problems.append(f"kokoro-local needs {V.KOKORO_PY}; run {V.TRACK / 'setup_kokoro.sh'}")
        if any(not s.silent for s in sc.sections) and not A.WHISPERX_PY.exists():
            problems.append(f"alignment needs {A.WHISPERX_PY} (the music-video track's venv)")
        return problems

    def take(self, sec: S.Section, voice: dict, out: Path) -> dict:
        return V.take(sec, voice, out)

    def align(self, sections: list[S.Section], records: dict, out: Path) -> dict:
        return A.align(sections, records, out)

    def bed(self, cue: dict, path: Path) -> None:
        """Generate one instrumental bed with music-video's song stage: empty lyrics, the cue's tags."""
        import comfy_client
        import generate_song as GS
        server = comfy_client.DEFAULT_SERVER
        try:
            urllib.request.urlopen(f"{server}/system_stats", timeout=5)
        except OSError as e:
            raise PreflightError(f"a bed must be generated but ComfyUI at {server} does not answer ({e}); "
                                 f"check ai2 and reserve it with reeve first") from e
        spec = cue["spec"]
        t = {"name": f"nvbed_{cue['key'][:12]}", "seconds": cue["gen_length"], "bpm": spec["bpm"],
             "key": spec["key"], "tags": spec["tags"], "lyrics": ""}
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as d:
            made, elapsed, qc = GS.generate(server, t, spec["seed"], Path(d), checkpoint=R.NM.CHECKPOINT)
            shutil.move(str(made), path)
        path.with_suffix(".json").write_text(json.dumps(
            {"spec": spec, "gen_length": cue["gen_length"], "checkpoint": R.NM.CHECKPOINT, "server": server,
             "elapsed_s": round(elapsed, 1), "qc": qc}, indent=2) + "\n")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _key(obj) -> str:
    return _sha(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode())


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def take_key(sec: S.Section, voice: dict, out: Path) -> str:
    rec = None
    if voice["backend"] == "owner-recorded":
        _, recipe = V._recording(sec, out)          # raises, naming the expected path, when it is missing
        rec = recipe["sha256"]
    return _key({"paragraphs": sec.text.paragraphs, "voice": voice, "recording": rec})


def align_key(sec: S.Section, record: dict, out: Path) -> str:
    return _key({"take": _sha((out / record["path"]).read_bytes()), "spans": A.spans_for(sec, record)})


class Run:
    def __init__(self, out: Path, script: Path, final: bool):
        self.out = out
        self.state = {"script": str(script), "final": final, "stages": {}}

    def stage(self, name: str, status: str, **detail) -> None:
        self.state["stages"][name] = {"status": status, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), **detail}
        (self.out / "run.json").write_text(json.dumps(self.state, indent=2) + "\n")


def run(script_path: Path, out: Path, *, final: bool = False, force: bool = False,
        tools: Tools | None = None) -> dict:
    """Run every stage; return run.json's contents. A stage error is recorded and re-raised."""
    tools = tools or Tools()
    out.mkdir(parents=True, exist_ok=True)
    r = Run(out, script_path, final)
    current = "script"
    try:
        sc = S.load(script_path)
        print(f"script   {sc.name}: {len(sc.sections)} sections, {len(sc.shots)} shots, voice {sc.voice['backend']}")

        current = "preflight"
        missing = [p for p in ("ffmpeg", "ffprobe") if shutil.which(p) is None] + tools.preflight(sc)
        if missing:
            raise PreflightError("; ".join(missing))
        r.stage("preflight", "done")

        current = "narration"
        records, made = {}, {}
        for sec in sc.sections:
            if sec.silent:
                continue
            key = take_key(sec, sc.voice, out)
            old = _load(out / "narration" / f"{sec.id}.json")
            if not force and old and old.get("key") == key and (out / old["path"]).exists():
                records[sec.id], made[sec.id] = old, "reused"
            else:
                rec = tools.take(sec, sc.voice, out)
                rec["key"] = key
                (out / "narration" / f"{sec.id}.json").write_text(json.dumps(rec, indent=2) + "\n")
                records[sec.id], made[sec.id] = rec, "made"
            print(f"take     {sec.id}: {records[sec.id]['duration']:.2f}s ({made[sec.id]})")
        r.stage("narration", "done", sections=made)

        current = "alignment"
        aligns, todo, amade = {}, [], {}
        for sec in sc.sections:
            if sec.silent:
                continue
            key = align_key(sec, records[sec.id], out)
            old = _load(out / "alignment" / f"{sec.id}.json")
            if not force and old and old.get("key") == key:
                aligns[sec.id], amade[sec.id] = old, "reused"
            else:
                todo.append((sec, key))
        if todo:
            fresh = tools.align([s for s, _ in todo], records, out)
            for sec, key in todo:
                fresh[sec.id]["key"] = key
                (out / "alignment" / f"{sec.id}.json").write_text(json.dumps(fresh[sec.id], indent=2) + "\n")
                aligns[sec.id], amade[sec.id] = fresh[sec.id], "made"
        print(f"align    {', '.join(f'{k} {v}' for k, v in amade.items()) or 'no narrated sections'}")
        r.stage("alignment", "done", sections=amade)

        current = "layout"
        m = L.layout(sc, records, aligns, out, final=final)
        L.write(m, out)
        K.write_srt(m["captions"], out / f"{sc.name}.srt")
        for w in m["warnings"]:
            print(f"   warning: {w}")
        slates = sum(s["kind"] == "slate" for s in m["shots"])
        print(f"layout   {m['duration']:.2f}s, {len(m['shots'])} shots, {slates} slate(s), {len(m['captions'])} cues")
        r.stage("layout", "done", duration=m["duration"], slates=slates, warnings=len(m["warnings"]))

        current = "bed"
        bmade = {}
        for cue in m["beds"]:
            path = out / cue["asset"]
            if force or not path.exists():
                tools.bed(cue, path)
                bmade[cue["id"]] = "made"
            else:
                bmade[cue["id"]] = "reused"
        if bmade:
            print(f"bed      {', '.join(f'{k} {v}' for k, v in bmade.items())}")
        r.stage("bed", "done", cues=bmade)

        current = "cards"
        cards = C.render_cards(m, out)
        r.stage("cards", "done", drawn=len(cards))

        current = "render"
        if force:
            shutil.rmtree(out / "work" / "cache", ignore_errors=True)
        t = time.time()
        stats: dict = {}
        video = R.render(m, out, out / f"{sc.name}.mp4", stats)
        print(f"render   {video} ({time.time() - t:.1f}s; segments {stats['segments_made']} made / "
              f"{stats['segments_reused']} reused, sections {stats['sections_made']} made / "
              f"{stats['sections_reused']} reused; {stats['loudness_i']} LUFS, {stats['true_peak']} dBTP, "
              f"bed ducked {stats['ducking_db']} dB)")
        r.stage("render", "done", output=video.name, **stats)
    except ERRORS as e:
        r.stage(current, "failed", error=str(e))
        raise
    return r.state
