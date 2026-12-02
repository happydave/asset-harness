#!/usr/bin/env python3
"""Checks for align_posthoc's language and model choice. Plain `python3 test_align_posthoc.py`.

No venv: WhisperX is a fake module in `sys.modules` that records what it was asked to load, and
Demucs is never reached.
"""
import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import align_posthoc as ap

FAILURES: list[str] = []


def check(label, cond, detail=""):
    print(f"{'ok  ' if cond else 'FAIL'} {label}{'' if cond else '  — ' + str(detail)}")
    if not cond:
        FAILURES.append(label)


# --- model resolution ---------------------------------------------------------------------------------
check("en, no model -> small.en", ap.resolve_model("en", None) == "small.en")
check("de, no model -> small", ap.resolve_model("de", None) == "small")
check("de, explicit medium -> medium", ap.resolve_model("de", "medium") == "medium")
check("en, explicit small -> small", ap.resolve_model("en", "small") == "small")
try:
    ap.resolve_model("de", "small.en"); check("de with small.en refused", False)
except ValueError as e:
    check("de with small.en refused, naming both", "small.en" in str(e) and "'de'" in str(e), e)
try:
    ap.resolve_model("de", "medium.en"); check("de with medium.en refused", False)
except ValueError:
    check("de with medium.en refused", True)

# --- the normaliser: whole tokens in any script, ASCII exactly as before -----------------------------------
import hashlib
import random
import re

check("normalize: für and Straße stay whole", ap.normalize("Wer singt dann für sie? Straße")
      == ["wer", "singt", "dann", "für", "sie", "strasse"], ap.normalize("Wer singt dann für sie? Straße"))
check("normalize: a decomposed ü is one letter", ap.normalize("fu\u0308r") == ["für"], ap.normalize("fu\u0308r"))
check("normalize: apostrophes kept, ’ mapped, underscore and hyphen separate",
      ap.normalize("solang' solang’ Hold-the line_x") == ["solang'", "solang'", "hold", "the", "line", "x"],
      ap.normalize("solang' solang’ Hold-the line_x"))
_OLD = re.compile(r"[a-z0-9']+")


def _old_normalize(text):
    """The rule before WI 2866, kept here so the ASCII property compares against it."""
    return _OLD.findall(text.lower().replace("’", "'"))


_rnd = random.Random(2866)
_mismatch = []
for _ in range(20000):
    _t = "".join(chr(_rnd.randrange(0, 128)) for _ in range(_rnd.randrange(0, 40)))
    if ap.normalize(_t) != _old_normalize(_t):
        _mismatch.append(_t)
check("normalize: 20000 random ASCII strings tokenise as before", not _mismatch, _mismatch[:3])
_sheet = json.loads((Path(__file__).with_name("inputs") / "clamor_hold_the_line.song.json").read_text())["lyrics"]
_tok = ap.normalize(_sheet)
check("normalize: the clamor sheet's tokens are unchanged (137, pinned before WI 2866)",
      len(_tok) == 137 and hashlib.sha256(" ".join(_tok).encode()).hexdigest()
      == "38917b0dfcec61fe91f5aa2ea0645de9ef9d2159c5ee4e40f5b7f9a8912bd5b2", len(_tok))
check("word_token: first token of a word", ap.word_token(" Für,") == "für", ap.word_token(" Für,"))
check("word_token: a word with no token gives None", ap.word_token("—") is None)
_heard = [{"token": ap.word_token(w), "start": float(i), "end": i + 0.5} for i, w in enumerate(["Grüße", "für", "Straße"])]
_line = ap.reconcile([("verse", "Grüße für Straße")], _heard, 10.0, ap.MIN_MATCH)[0]
check("reconcile: the sheet goes through the same rule as the heard words (a non-ASCII line matches)",
      _line.confidence == "high" and (_line.start, _line.end) == (0.0, 2.5), _line)
check("word_token: a word with several tokens gives its first", ap.word_token("Hold-the") == "hold", ap.word_token("Hold-the"))

# --- transcribe passes the language to both WhisperX calls ---------------------------------------------
seen = {}


class _Model:
    def transcribe(self, audio, batch_size):
        return {"segments": [{"text": "x"}]}


def _load_model(name, device, compute_type, language):
    seen["model"] = (name, language)
    return _Model()


def _load_align_model(language_code, device):
    seen["align_language"] = language_code
    return object(), {}


fake = types.ModuleType("whisperx")
fake.load_audio = lambda path: "audio"
fake.load_model = _load_model
fake.load_align_model = _load_align_model
fake.align = lambda segs, m, meta, audio, device, return_char_alignments: {
    "segments": [{"words": [{"word": "Stein", "start": 1.0, "end": 1.5}, {"word": "und"},
                            {"word": "Hold-the", "start": 2.0, "end": 2.5}, {"word": "—", "start": 3.0, "end": 3.1}]}]}
sys.modules["whisperx"] = fake

words = ap.transcribe(Path("v.wav"), "cpu", "small", "int8", "de")
check("transcribe de: load_model gets the model and language de", seen.get("model") == ("small", "de"), seen)
check("transcribe de: load_align_model gets language_code de", seen.get("align_language") == "de", seen)
check("transcribe de: timed words come back by their first token; untimed and tokenless ones are dropped",
      words == [{"token": "stein", "start": 1.0, "end": 1.5}, {"token": "hold", "start": 2.0, "end": 2.5}], words)
seen.clear()
ap.transcribe(Path("v.wav"), "cpu", "small.en", "int8")
check("transcribe default: language en to both calls", seen == {"model": ("small.en", "en"), "align_language": "en"}, seen)
raw = ap.recognise(Path("v.wav"), "cpu", "small", "int8", "de")
check("recognise: timed raw words, the tokenless one kept, the untimed one dropped",
      raw == [{"word": "Stein", "start": 1.0, "end": 1.5}, {"word": "Hold-the", "start": 2.0, "end": 2.5},
              {"word": "—", "start": 3.0, "end": 3.1}], raw)
check("heard_tokens(recognise) is what transcribe returns", ap.heard_tokens(raw) == words, ap.heard_tokens(raw))

# --- notes ---------------------------------------------------------------------------------------------
before = ("demucs htdemucs vocal stem; whisper=small.en; 133 words recognised; "
          "16/16 lines matched >= 34% of tokens; separation 12s, asr+align 34s")
got = ap.run_notes("demucs htdemucs vocal stem", "small.en", "en", 133, 16, 16, 0.34, 12.4, 34.0)
check("en notes are the text written before the language option", got == before, got)
got = ap.run_notes("demucs htdemucs vocal stem", "small", "de", 90, 20, 21, 0.34, 12.4, 34.0)
check("de notes name the model and the language",
      got.startswith("demucs htdemucs vocal stem; whisper=small; language=de; 90 words recognised;"), got)

# --- main: the language reaches WhisperX, the model follows it, the notes record both ------------------
import json
import tempfile

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    sheet = tmp / "s.txt"
    sheet.write_text("[verse]\nNamen im Stein\n")
    ran = []
    ap.separate_vocals = lambda audio, work, device: ran.append("demucs") or tmp / "v.wav"
    ap.probe_duration = lambda audio: 10.0
    seen.clear()
    sys.argv = ["align_posthoc.py", "--audio", str(tmp / "a.flac"), "--lyrics", str(sheet),
                "--out", str(tmp / "tl"), "--language", "de"]
    ap.main()
    notes = json.loads((tmp / "tl.timeline.json").read_text())["notes"]
    check("main de: WhisperX loads small with language de", seen == {"model": ("small", "de"), "align_language": "de"}, seen)
    check("main de: notes name whisper=small and language=de", "whisper=small; language=de;" in notes, notes)

    # a sheet with a repeated chorus prints its repeated-section line; a sheet without one does not
    import contextlib
    import io
    rep = tmp / "rep.txt"
    rep.write_text("[chorus]\nNamen im Stein\nStein und Namen\n[verse]\nx\n[chorus]\nNamen im Stein\nStein und Namen\n")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        sys.argv = ["align_posthoc.py", "--audio", str(tmp / "a.flac"), "--lyrics", str(rep), "--out", str(tmp / "rep")]
        ap.main()
    check("main: a repeated chorus prints its chorus x2 line", "  chorus x2:" in out.getvalue(), out.getvalue())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        sys.argv = ["align_posthoc.py", "--audio", str(tmp / "a.flac"), "--lyrics", str(sheet), "--out", str(tmp / "norep")]
        ap.main()
    check("main: a sheet with no repeated section prints no repeat line", " x2:" not in out.getvalue() and "wrote" in out.getvalue(),
          out.getvalue())

    # no --language and no --model: English, small.en, and the notes name no language
    seen.clear()
    sys.argv = ["align_posthoc.py", "--audio", str(tmp / "a.flac"), "--lyrics", str(sheet), "--out", str(tmp / "en")]
    ap.main()
    notes = json.loads((tmp / "en.timeline.json").read_text())["notes"]
    check("main default: WhisperX loads small.en with language en", seen == {"model": ("small.en", "en"), "align_language": "en"}, seen)
    check("main default: notes name whisper=small.en and no language", "whisper=small.en; 2 words" in notes and "language=" not in notes, notes)
    sys.argv = ["align_posthoc.py", "--audio", str(tmp / "a.flac"), "--lyrics", str(sheet), "--out", str(tmp / "tl"),
                "--language", "de"]

    # --- the words file ------------------------------------------------------------------------------
    import timeline as T
    ap.probe_duration = lambda audio: 10.0004   # more than 3 decimals: the record keeps it unrounded
    ws = tmp / "ws.txt"
    ws.write_text("[chorus]\nStein\nHold on\n[verse]\nx y\n[chorus]\nStein\nHold on\n")
    sys.argv = ["align_posthoc.py", "--audio", str(tmp / "a.flac"), "--lyrics", str(ws), "--out", str(tmp / "w"),
                "--language", "de"]
    ap.main()
    wpath = tmp / "w.words.json"
    check("words: <stem>.words.json is written beside <stem>.timeline.json",
          wpath.exists() and (tmp / "w.timeline.json").exists(), sorted(p.name for p in tmp.iterdir()))
    rec = json.loads(wpath.read_text(encoding="utf-8"))
    check("words: the timed raw words, a tokenless one kept and an untimed one dropped",
          rec["words"] == [{"word": "Stein", "start": 1.0, "end": 1.5}, {"word": "Hold-the", "start": 2.0, "end": 2.5},
                           {"word": "—", "start": 3.0, "end": 3.1}], rec["words"])
    check("words: provenance fields",
          [k for k in rec] == ["audio", "duration", "language", "model", "compute_type", "device", "route",
                               "min_match", "lyrics", "versions", "words"]
          and (rec["audio"], rec["duration"], rec["language"], rec["model"], rec["compute_type"], rec["device"],
               rec["route"], rec["min_match"], rec["lyrics"]) == ("a.flac", 10.0004, "de", "small", "int8", "cpu",
                                                                  "demucs-whisperx", 0.34, str(ws))
          and sorted(rec["versions"]) == sorted(ap.TOOL_PACKAGES), rec)
    from importlib import metadata as _md
    check("tool_versions: an installed package's version, None for an absent one",
          ap.tool_versions(["pip", "no-such-package-2891"]) == {"pip": _md.version("pip"), "no-such-package-2891": None},
          ap.tool_versions(["pip", "no-such-package-2891"]))
    written = (tmp / "w.timeline.json").read_text()
    wtl = T.from_json(written)
    rlines = ap.replay(rec, T.parse_lyric_sheet(ws.read_text()), rec["min_match"])
    rebuilt = T.to_json(T.Timeline(audio=wtl.audio, duration=wtl.duration, route=wtl.route, lines=rlines, notes=wtl.notes))
    check("words: replaying the written file gives the written timeline's bytes", rebuilt == written,
          [(l.start, l.end, l.confidence) for l in rlines])
    check("words: the replayed timeline has high and low lines (the case is not trivial)",
          {l.confidence for l in rlines} == {"high", "low"}, [l.confidence for l in rlines])

    # written before reconcile: a run that fails there still leaves its words
    real_reconcile = ap.reconcile
    def _boom(*a, **kw):
        raise RuntimeError("reconcile failed")
    ap.reconcile = _boom
    sys.argv = ["align_posthoc.py", "--audio", str(tmp / "a.flac"), "--lyrics", str(ws), "--out", str(tmp / "fail")]
    try:
        ap.main(); raised = False
    except RuntimeError:
        raised = True
    ap.reconcile = real_reconcile
    check("words: a run that fails in reconcile still wrote its words file",
          raised and (tmp / "fail.words.json").exists() and not (tmp / "fail.timeline.json").exists(), raised)

    # non-ASCII words are written as UTF-8, not escaped
    real_align = fake.align
    fake.align = lambda segs, m, meta, audio, device, return_char_alignments: {
        "segments": [{"words": [{"word": "für", "start": 1.0, "end": 1.2}, {"word": "Straße", "start": 1.3, "end": 1.8}]}]}
    sys.argv = ["align_posthoc.py", "--audio", str(tmp / "a.flac"), "--lyrics", str(ws), "--out", str(tmp / "u"),
                "--language", "de"]
    ap.main()
    fake.align = real_align
    ub = (tmp / "u.words.json").read_bytes()
    check("words: non-ASCII written as UTF-8, unescaped", "für".encode() in ub and "Straße".encode() in ub
          and b"\\u00fc" not in ub, ub[-120:])
    ap.probe_duration = lambda audio: 10.0

    # an English-only model for a German song is refused before any work
    ran.clear(); seen.clear()
    sys.argv[-2:] = ["--language", "de"]
    sys.argv += ["--model", "small.en"]
    try:
        ap.main(); refused = None
    except SystemExit as e:
        refused = str(e)
    check("main: small.en with de refused before any work",
          refused is not None and "English-only" in refused and ran == [] and seen == {}, (refused, ran, seen))

print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED: {FAILURES}")
    sys.exit(1)
print("all align_posthoc checks passed")
