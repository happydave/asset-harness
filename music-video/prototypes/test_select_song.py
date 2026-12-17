#!/usr/bin/env python3
"""Checks for select_song.py. Plain `python3 test_select_song.py`; no server, no venv, no GPU.

The sweep and the scorer are injected fakes; build_record is pure, so the veto rule, the ranking and
the record shape are exercised deterministically. One check lands a record into a fixture manifest
through apply_into and validates it with manifest.py.
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifest as M
import select_song as ss

FAILURES: list[str] = []


def check(label, cond, detail=""):
    print(f"{'ok  ' if cond else 'FAIL'} {label}{'' if cond else '  — ' + str(detail)}")
    if not cond:
        FAILURES.append(label)


SPEC = json.loads((Path(__file__).with_name("inputs") / "clamor_hold_the_line.song.json").read_text())


def sweep(tmp: Path, seeds, truncated=()):
    out = {}
    for s in seeds:
        p = tmp / f"{SPEC['name']}_seed{s}.flac"
        p.write_bytes(b"fLaC")
        out[s] = {"path": p, "qc": {"truncated": s in truncated, "end_decay_s": 1.0,
                                    "true_peak_dbtp": -1.0}}
    return out


def scores(tmp, ce: dict, deterministic=True, version="0.0.4"):
    return {"scores": {f"{SPEC['name']}_seed{s}": {"CE": v, "CU": 5.0, "PC": 5.0, "PQ": 5.0}
                       for s, v in ce.items()},
            "controls": {"audiobox_deterministic": deterministic}, "version": version}


with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)

    # helpers
    h1, h2 = ss.spec_hashes(SPEC), ss.spec_hashes({**SPEC, "lyrics": SPEC["lyrics"] + "\nextra"})
    check("spec hash changes with lyrics", h1["spec_sha256"] != h2["spec_sha256"] and h1["lyrics_sha256"] != h2["lyrics_sha256"])
    check("spec hash ignores name", ss.spec_hashes({**SPEC, "name": "other"}) == h1)

    # language: a spec without one hashes as it did before the field existed
    pinned = {"spec_sha256": "37b65d77bb14f979c71b725a35d66b9ac43758cea68ac2f7295499e19cd6b552",
              "lyrics_sha256": "2b9a5e3290b2de99ceace79c665b1c8bf17e4653581ed66452823b4cbd0b92a3"}
    check("language: fixture spec has none", "language" not in SPEC)
    check("language: no language hashes as before", h1 == pinned, h1)
    check("language: explicit en hashes as before", ss.spec_hashes({**SPEC, "language": "en"}) == pinned)
    hde = ss.spec_hashes({**SPEC, "language": "de"})
    check("language: de changes the spec hash, not the lyrics hash",
          hde["spec_sha256"] != pinned["spec_sha256"] and hde["lyrics_sha256"] == pinned["lyrics_sha256"], hde)
    rde = ss.build_record({**SPEC, "language": "de"}, sweep(tmp, [701, 702]), scores(tmp, {701: 7.0, 702: 7.5}),
                          out_dir=tmp, checkpoint="turbo")
    check("language: every de recipe records de", [c["recipe"]["language"] for c in rde["candidates"]] == ["de", "de"])
    check("language: de provenance carries the de hash", rde["candidates"][0]["provenance"]["spec_sha256"] == hde["spec_sha256"])
    ren = ss.build_record(SPEC, sweep(tmp, [701]), scores(tmp, {701: 7.0}), out_dir=tmp, checkpoint="turbo")
    check("language: a spec without one records en", ren["candidates"][0]["recipe"]["language"] == "en")
    bad = tmp / "bad.song.json"
    bad.write_text(json.dumps({**SPEC, "language": "German"}))
    try:
        ss.load_spec(bad); check("language: load_spec refuses 'German'", False)
    except SystemExit as e:
        check("language: load_spec refuses 'German', naming language", "language" in str(e) and "German" in str(e), e)
    good = tmp / "good.song.json"
    good.write_text(json.dumps({**SPEC, "language": "de"}))
    check("language: load_spec keeps a valid language", ss.load_spec(good)["language"] == "de")

    # happy path
    sw = sweep(tmp, [701, 702, 703])
    rec = ss.build_record(SPEC, sw, scores(tmp, {701: 7.1, 702: 7.9, 703: 7.4}), out_dir=tmp, checkpoint="turbo")
    verd = {c["recipe"]["seed"]: c["verdict"] for c in rec["candidates"]}
    check("happy: top CE chosen", verd == {701: "passed-over", 702: "chosen", 703: "passed-over"}, verd)
    check("happy: audio is the chosen asset", rec["audio"] == f"{SPEC['name']}_seed702.flac", rec["audio"])
    check("happy: pick is machine-auto with reason", rec["pick"]["picked_by"] == "machine-auto" and "7.9" in rec["pick"]["reason"])
    check("happy: exit 0", ss.record_exit_code(rec) == 0)
    c0 = rec["candidates"][0]
    check("record: recipe carries seed/unet/steps/cfg", c0["recipe"]["seed"] == 701 and c0["recipe"]["unet"].endswith("turbo_bf16.safetensors")
          and c0["recipe"]["steps"] == 8 and c0["recipe"]["cfg"] == 1.0, c0["recipe"])
    check("record: scores carry audiobox axes + qc", {"audiobox_CE", "audiobox_CU", "audiobox_PC", "audiobox_PQ", "true_peak_dbtp", "truncated"} <= set(c0["scores"]))
    check("record: provenance carries spec hash + checkpoint", c0["provenance"]["checkpoint"] == "turbo" and len(c0["provenance"]["spec_sha256"]) == 64)
    check("record: scorer versions", rec["scorer_versions"] == {"audio_qc": "wi1046", "audiobox_aesthetics": "0.0.4"}, rec["scorer_versions"])
    check("record: candidates round-trip the substrate dataclasses",
          all(M.Candidate(**c).verdict in M.VERDICTS for c in rec["candidates"]) and M.Pick(**rec["pick"]).picked_by in M.PICKERS)

    # veto rule: the best CE is truncated
    sw = sweep(tmp, [701, 702, 703], truncated=(702,))
    rec = ss.build_record(SPEC, sw, scores(tmp, {701: 7.1, 702: 9.9, 703: 7.4}), out_dir=tmp, checkpoint="turbo")
    verd = {c["recipe"]["seed"]: (c["verdict"], c["culled_by"]) for c in rec["candidates"]}
    check("veto: truncated top-CE is culled by qc:truncation, not promoted",
          verd[702] == ("culled", "qc:truncation") and verd[703] == ("chosen", ""), verd)
    check("veto: exit 0 (a pick exists)", ss.record_exit_code(rec) == 0)

    # all truncated
    rec = ss.build_record(SPEC, sweep(tmp, [701, 702], truncated=(701, 702)), scores(tmp, {701: 8, 702: 9}), out_dir=tmp, checkpoint="turbo")
    check("all truncated: no pick, exit 2, message says re-roll", rec["pick"] is None and ss.record_exit_code(rec) == 2 and "re-roll" in rec["no_pick_reason"])

    # no candidates
    rec = ss.build_record(SPEC, {}, {"error": "nothing to score"}, out_dir=tmp, checkpoint="turbo")
    check("no candidates: exit 2", ss.record_exit_code(rec) == 2 and rec["audio"] is None)

    # scorer failed
    rec = ss.build_record(SPEC, sweep(tmp, [701, 702]), {"error": "scoring venv not found at X; create it: ..."}, out_dir=tmp, checkpoint="turbo")
    check("no score: survivors recorded, no pick, exit 1, fix in reason",
          all(c["verdict"] == "survivor" for c in rec["candidates"]) and rec["pick"] is None
          and ss.record_exit_code(rec) == 1 and "create it" in rec["no_pick_reason"])

    # determinism failed
    rec = ss.build_record(SPEC, sweep(tmp, [701, 702]), scores(tmp, {701: 8, 702: 9}, deterministic=False), out_dir=tmp, checkpoint="turbo")
    check("determinism failed: scores kept, no pick, exit 1",
          rec["candidates"][1]["scores"]["audiobox_CE"] == 9 and rec["pick"] is None and ss.record_exit_code(rec) == 1
          and "determinism" in rec["no_pick_reason"])

    # a candidate without a score cannot be chosen
    rec = ss.build_record(SPEC, sweep(tmp, [701, 702]), scores(tmp, {701: 6.0}), out_dir=tmp, checkpoint="turbo")
    check("unscored candidate is never chosen", rec["audio"].endswith("seed701.flac"))

    # resume: an existing file is not regenerated (generate_sweep with a fake client)
    calls = []
    class FakeCC:
        DEFAULT_SERVER = "x"
        @staticmethod
        def queue(server, graph): calls.append("queue"); return "pid"
        @staticmethod
        def wait_for_history(server, pid, label=""): return {"outputs": {}}
        @staticmethod
        def download_outputs(server, hist, stem, kinds=()):
            p = Path(str(stem) + ".flac"); p.write_bytes(b"fLaC"); return [p]
    real_cc, real_pp = ss.comfy_client, ss.gs._postprocess
    ss.comfy_client = FakeCC
    ss.gs._postprocess = lambda path, ceiling: {"truncated": False, "end_decay_s": 1.0, "true_peak_dbtp": -1.0}
    try:
        rdir = tmp / "resume"; rdir.mkdir()
        (rdir / f"{SPEC['name']}_seed701.flac").write_bytes(b"fLaC")
        sw = ss.generate_sweep("x", SPEC, [701, 702], rdir, checkpoint="turbo", ceiling=-1.0)
        check("resume: existing seed not re-queued, new seed queued", calls == ["queue"] and set(sw) == {701, 702}, calls)
    finally:
        ss.comfy_client, ss.gs._postprocess = real_cc, real_pp

    # --into a fixture manifest
    mdir = tmp / "cut"; mdir.mkdir(); (mdir / "assets").mkdir()
    songdir = tmp / "song"; songdir.mkdir()
    sw = sweep(songdir, [701, 702])
    rec = ss.build_record(SPEC, sw, scores(tmp, {701: 7.0, 702: 8.0}), out_dir=songdir, checkpoint="turbo")
    (mdir / "old.flac").write_bytes(b"fLaC"); (mdir / "assets" / "s0.png").write_bytes(b"png")
    m = M.Manifest(audio="old.flac", duration=10.0, source_timeline="t.json",
                   shots=[M.Shot(index=0, section="verse", lines=[{"index": 0, "text": "x"}], t_start=0, t_end=10.0,
                                 kind="still", prompt="p", asset="assets/s0.png")])
    mpath = mdir / "m.json"; M.write(m, mpath)
    ss.apply_into(rec, mpath, songdir)
    m2 = M.from_json(mpath.read_text())
    check("into: audio points at the chosen file relative to the manifest", m2.audio == "../song/clamor_hold_the_line_seed702.flac", m2.audio)
    check("into: song block landed and validates", len(m2.song_candidates) == 2 and m2.song_pick.picked_by == "machine-auto"
          and m2.scorer_versions.get("audiobox_aesthetics") == "0.0.4")
    M.validate(m2, manifest_dir=mdir)
    check("into: manifest validates with assets on disk", True)
    # refused --into: chosen file missing on disk
    (songdir / f"{SPEC['name']}_seed702.flac").unlink()
    try:
        ss.apply_into(rec, mpath, songdir); check("into: missing chosen file refused", False)
    except M.ManifestError:
        check("into: missing chosen file refused", True)
    check("into: refused write left the manifest intact", M.from_json(mpath.read_text()).audio == m2.audio)

# --- the structure check: a take that departs from its sheet is vetoed ------------------------------------
import contextlib
import io
import align_posthoc as AP
import timeline as T

FIX = Path(__file__).resolve().parent / "fixtures" / "asr_words"
CLAMOR = T.parse_lyric_sheet(SPEC["lyrics"])
RUN701, RUN702, WI1001 = "clamor_seed701_run.words.json", "clamor_seed702_run.words.json", "clamor_seed701_wi1001.words.json"
SHIFTS0_702 = "clamor_seed702_shifts0.words.json"
CLAMOR_CE = {701: 7.2887, 702: 7.3079, 703: 7.2506}   # the WI 1180 run's record


def fake_align(plan: dict, calls: list):
    """align(audio, sheet, out_stem, language): writes the timeline a fixture replays to, or raises."""
    def align(audio, sheet, out_stem, language):
        seed = int(Path(audio).stem.rsplit("seed", 1)[1])
        calls.append((seed, Path(sheet), Path(out_stem), language))
        what = plan[seed]
        if isinstance(what, Exception):
            raise what
        d = json.loads((FIX / what).read_text())
        words = d["words"] if "token" in d["words"][0] else AP.heard_tokens(d["words"])
        lines = AP.reconcile(T.parse_lyric_sheet(Path(sheet).read_text()), words, d["duration"], AP.MIN_MATCH)
        path = Path(out_stem).with_suffix(".timeline.json")
        path.write_text(T.to_json(T.Timeline(audio=d["audio"], duration=d["duration"], route="demucs-whisperx", lines=lines)))
        return path
    return align


def by_seed(rec):
    return {c["recipe"]["seed"]: c for c in rec["candidates"]}


with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    sw = sweep(tmp, [701, 702, 703], truncated=(703,))
    sc = scores(tmp, CLAMOR_CE)

    # 1. the WI 1180 Clamor record re-derived: 702 vetoed, 701 chosen
    calls = []
    st = ss.check_structure(SPEC, sw, tmp, align=fake_align({701: RUN701, 702: RUN702}, calls))
    rec = ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo", structure=st)
    c = by_seed(rec)
    check("structure: 702 culled by qc:sheet-departure in its chorus",
          (c[702]["verdict"], c[702]["culled_by"], c[702]["scores"].get("sheet_departure")) == ("culled", "qc:sheet-departure", ["chorus"]),
          c[702])
    check("structure: 701 chosen (the top CE among the unvetoed)", c[701]["verdict"] == "chosen" and rec["audio"] == c[701]["asset"], c[701])
    check("structure: 703 stays culled by truncation and is never aligned",
          (c[703]["verdict"], c[703]["culled_by"]) == ("culled", "qc:truncation") and 703 not in [x[0] for x in calls], calls)
    check("structure: repeat_max_difference_s recorded (702 4.91, 701 0.01)",
          (c[702]["scores"].get("repeat_max_difference_s"), c[701]["scores"].get("repeat_max_difference_s")) == (4.91, 0.01))
    check("structure: scorer_versions names the check", rec["scorer_versions"].get("structure") == "wi3201", rec["scorer_versions"])
    check("structure: a take that departs and has a low section is named by the departure, with both recorded",
          (c[702]["scores"].get("sheet_departure"), c[702]["scores"].get("low_sections")) == (["chorus"], ["verse (2 of 2)"]), c[702]["scores"])
    check("structure: a take with no low section has no low_sections key", "low_sections" not in c[701]["scores"], c[701]["scores"])
    check("structure: exit code 0 with a pick", ss.record_exit_code(rec) == 0)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ss.print_summary(rec)
    check("structure: the summary shows the gate and the departure",
          "[qc:sheet-departure]" in out.getvalue() and "departs from the sheet in chorus" in out.getvalue(), out.getvalue())

    # 2. without the step: today's pick
    rec0 = ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo")
    check("structure: without the step, 702 is chosen as before and no structure version",
          by_seed(rec0)[702]["verdict"] == "chosen" and "structure" not in rec0["scorer_versions"], rec0["scorer_versions"])

    # 3. every unvetoed candidate departs
    st3 = ss.check_structure(SPEC, sw, tmp, align=fake_align({701: RUN702, 702: RUN702}, []))
    rec3 = ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo", structure=st3)
    check("structure: all culled by truncation or departure -> no pick, exit 2, both gates named",
          rec3["pick"] is None and ss.record_exit_code(rec3) == 2 and "truncation" in rec3["no_pick_reason"]
          and "sheet departure" in rec3["no_pick_reason"], rec3["no_pick_reason"])

    # 3b. 702 as the aligner reads it now: no departure, verse 2 wholly low
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        stl = ss.check_structure(SPEC, sw, tmp, align=fake_align({701: RUN701, 702: SHIFTS0_702}, []))
    recl = ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo", structure=stl)
    cl = by_seed(recl)
    check("low section: 702 culled by qc:low-section alone, naming verse 2",
          (cl[702]["verdict"], cl[702]["culled_by"], cl[702]["scores"].get("low_sections"), "sheet_departure" in cl[702]["scores"])
          == ("culled", "qc:low-section", ["verse (2 of 2)"], False), cl[702])
    check("low section: 701 chosen, exit 0", cl[701]["verdict"] == "chosen" and recl["audio"] == cl[701]["asset"]
          and ss.record_exit_code(recl) == 0, cl[701])
    seed_lines = [ln for ln in out.getvalue().splitlines() if "low in" in ln]
    check("low section: the seed's line names it, for 702 only",
          len(seed_lines) == 1 and seed_lines[0].startswith("seed 702:") and seed_lines[0].endswith("every line low in verse (2 of 2)"), out.getvalue())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ss.print_summary(recl)
    check("low section: the summary shows the gate and the section",
          "[qc:low-section]" in out.getvalue() and out.getvalue().count("every line low in verse (2 of 2)") == 1, out.getvalue())

    # 3b'. the same read of 702 under a verse tag with a comma: still a section of its own
    comma = {**SPEC, "lyrics": "[verse - slow, minor]".join(SPEC["lyrics"].rsplit("[verse]", 1))}
    recc = ss.build_record(comma, sw, sc, out_dir=tmp, checkpoint="turbo",
                           structure=ss.check_structure(comma, sw, tmp, align=fake_align({701: RUN701, 702: SHIFTS0_702}, [])))
    cc = by_seed(recc)
    check("low section: a tag with a comma is read, so 702 is culled by its own section and 701 chosen",
          (cc[702]["culled_by"], cc[702]["scores"].get("low_sections"), cc[701]["verdict"])
          == ("qc:low-section", ["verse - slow, minor (2 of 2)"], "chosen"), cc[702])

    # 3c. truncation is named first; the other fact is still recorded
    trunc = by_seed(ss.build_record(SPEC, sweep(tmp, [701, 702], truncated=(702,)), sc, out_dir=tmp, checkpoint="turbo", structure=stl))[702]
    check("low section: a truncated take is named by truncation, with the section recorded",
          (trunc["culled_by"], trunc["scores"].get("low_sections")) == ("qc:truncation", ["verse (2 of 2)"]), trunc)

    # 3d. every take culled, one of them by a low section alone
    rec3d = ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo", structure={**stl, 701: st3[701]})
    check("low section: all culled -> no pick, exit 2, the three gates named",
          rec3d["pick"] is None and ss.record_exit_code(rec3d) == 2
          and all(w in rec3d["no_pick_reason"] for w in ("truncation", "sheet departure", "low section")), rec3d["no_pick_reason"])

    # 3e. a timeline that is not the sheet's: unreadable, never clean
    def short_align(audio, sheet, out_stem, language):
        path = fake_align({701: RUN701, 702: SHIFTS0_702}, [])(audio, sheet, out_stem, language)
        tl = T.from_json(path.read_text())
        tl.lines.pop()
        path.write_text(T.to_json(tl))
        return path
    rec3e = ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo", structure=ss.check_structure(SPEC, sw, tmp, align=short_align))
    check("low section: a timeline one line short is an unreadable take -> no pick, exit 1",
          "not the sheet's lines" in by_seed(rec3e)[702]["scores"].get("structure_check_error", "")
          and rec3e["pick"] is None and ss.record_exit_code(rec3e) == 1, rec3e["no_pick_reason"])

    # 3f. a structure result without the key is a bug, not a clean take
    try:
        ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo", structure={702: {"report": [], "departs": []}})
        missing = None
    except KeyError as e:
        missing = e.args[0]
    check("low section: a structure result without low_sections raises", missing == "low_sections", missing)

    # 4. align raises for the would-be pick: fail closed
    try:
        st4, raised = ss.check_structure(SPEC, sw, tmp, align=fake_align({701: RUN701, 702: RuntimeError("demucs died")}, [])), None
    except Exception as e:  # noqa: BLE001
        st4, raised = {}, e
    check("structure: an align error is recorded, never raised by the step", raised is None and "error" in st4.get(702, {}), raised)
    rec4 = ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo", structure=st4)
    check("structure: the would-be pick unreadable -> no pick, exit 1, reason names the check and error",
          rec4["pick"] is None and ss.record_exit_code(rec4) == 1 and "structure check" in rec4["no_pick_reason"]
          and "demucs died" in rec4["no_pick_reason"], rec4["no_pick_reason"])
    check("structure: the unreadable take carries its error and is not culled",
          "demucs died" in by_seed(rec4)[702]["scores"].get("structure_check_error", "") and by_seed(rec4)[702]["verdict"] != "culled",
          by_seed(rec4)[702])

    # 4b. align raises for a take that would not be picked: recorded, printed, pick stands
    st4b = ss.check_structure(SPEC, sw, tmp, align=fake_align({701: RuntimeError("venv broke"), 702: WI1001}, []))
    rec4b = ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo", structure=st4b)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ss.print_summary(rec4b)
    check("structure: an error on a take not picked leaves the pick (702 by CE)",
          by_seed(rec4b)[702]["verdict"] == "chosen" and by_seed(rec4b)[701]["verdict"] == "passed-over", rec4b["candidates"])
    check("structure: that error is recorded and printed",
          "venv broke" in by_seed(rec4b)[701]["scores"].get("structure_check_error", "")
          and "structure check could not run: RuntimeError: venv broke" in out.getvalue(), out.getvalue())

    # 5. the sheet, the language and the out stem
    calls = []
    sub = tmp / "five"
    sub.mkdir()
    ss.check_structure(SPEC, sweep(sub, [701, 702]), sub, align=fake_align({701: RUN701, 702: RUN701}, calls))
    check("structure: the sheet is written once to <name>.lyrics.txt and passed to every call",
          (sub / f"{SPEC['name']}.lyrics.txt").read_text() == SPEC["lyrics"]
          and {x[1] for x in calls} == {sub / f"{SPEC['name']}.lyrics.txt"}, calls)
    check("structure: an English spec aligns in en; the out stem is <take stem>_posthoc",
          [x[3] for x in calls] == ["en", "en"] and calls[0][2] == sub / f"{SPEC['name']}_seed701_posthoc", calls)
    calls = []
    ss.check_structure({**SPEC, "language": "de"}, sweep(sub, [701]), sub, align=fake_align({701: RUN701}, calls))
    check("structure: a German spec aligns in de", [x[3] for x in calls] == ["de"], calls)

    # 6. the default aligner refuses a missing venv before running anything
    real_venv, ran = ss.ALIGN_VENV_PY, []
    real_run = ss.subprocess.run
    ss.ALIGN_VENV_PY = tmp / "no-venv" / "python"
    ss.subprocess.run = lambda *a, **kw: ran.append(a) or type("Ran", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    try:
        ss.align_take(tmp / "a.flac", tmp / "s.txt", tmp / "o", "en"); err = None
    except FileNotFoundError as e:
        err = str(e)
    ss.ALIGN_VENV_PY, ss.subprocess.run = real_venv, real_run
    check("structure: align_take raises on a missing venv before running anything",
          err is not None and "venv missing" in err and ran == [], (err, ran))
    venv = tmp / "venv-python"
    venv.write_text("")
    ss.ALIGN_VENV_PY, ran = venv, []
    ss.subprocess.run = lambda cmd, **kw: ran.append(cmd) or type("Ran", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    got = ss.align_take(tmp / "a.flac", tmp / "s.txt", tmp / "songdir" / "a_posthoc", "de")
    ss.ALIGN_VENV_PY, ss.subprocess.run = real_venv, real_run
    pairs = list(zip(ran[0], ran[0][1:])) if ran else []
    check("structure: align_take puts Demucs's work under the song's folder and returns the timeline path",
          ("--work", str(tmp / "songdir" / "work")) in pairs and ("--language", "de") in pairs
          and got == tmp / "songdir" / "a_posthoc.timeline.json", (ran, got))

    # 7. resume: a timeline already on disk is not reused
    stale = tmp / f"{SPEC['name']}_seed701_posthoc.timeline.json"
    d702 = json.loads((FIX / RUN702).read_text())
    stale.write_text(T.to_json(T.Timeline(audio="x.flac", duration=75.0, route="demucs-whisperx",
                                          lines=AP.reconcile(CLAMOR, d702["words"], 75.0, AP.MIN_MATCH))))
    calls = []
    st7 = ss.check_structure(SPEC, sw, tmp, align=fake_align({701: RUN701, 702: WI1001}, calls))
    check("structure: a resumed stage re-aligns rather than reading an old timeline",
          701 in [x[0] for x in calls] and st7[701]["departs"] == [], st7.get(701))

    # 8. every align raises (the venv-missing shape)
    boom = RuntimeError("venv missing")
    st8 = ss.check_structure(SPEC, sw, tmp, align=fake_align({701: boom, 702: boom}, []))
    rec8 = ss.build_record(SPEC, sw, sc, out_dir=tmp, checkpoint="turbo", structure=st8)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ss.print_summary(rec8)
    check("structure: every take unreadable -> each records its error, none vetoed, no pick, exit 1",
          all("structure_check_error" in by_seed(rec8)[s]["scores"] for s in (701, 702))
          and not any(c["culled_by"] == "qc:sheet-departure" for c in rec8["candidates"])
          and rec8["pick"] is None and ss.record_exit_code(rec8) == 1, rec8["no_pick_reason"])
    check("structure: and each error is printed", out.getvalue().count("structure check could not run") == 2, out.getvalue())

    # main runs the step between the sweep and the pick
    mdir = tmp / "main"
    real = (ss.generate_sweep, ss.score_audiobox, ss.check_structure)
    seen_main = []
    ss.generate_sweep = lambda server, spec, seeds, out_dir, **kw: sweep(out_dir, seeds, truncated=(703,))
    ss.score_audiobox = lambda paths: sc
    ss.check_structure = lambda spec, sw_, out_dir: seen_main.append(sorted(sw_)) or {
        701: {"report": [], "departs": [], "low_sections": []}, 702: {"report": [], "departs": ["chorus"], "low_sections": []}}
    spec_path = tmp / "spec.json"
    spec_path.write_text(json.dumps(SPEC))
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            mdir.mkdir()
            rc_main = ss.main(["--spec", str(spec_path), "--out", str(mdir)])
    finally:
        ss.generate_sweep, ss.score_audiobox, ss.check_structure = real
    mrec = json.loads((mdir / f"{SPEC['name']}.song.json").read_text())
    check("structure: main runs the check and records the veto (701 chosen, 702 culled)",
          rc_main == 0 and seen_main == [[701, 702, 703]] and by_seed(mrec)[702]["culled_by"] == "qc:sheet-departure"
          and by_seed(mrec)[701]["verdict"] == "chosen", (rc_main, seen_main, mrec["no_pick_reason"]))

print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED: {FAILURES}"); sys.exit(1)
print("all select_song checks passed")
