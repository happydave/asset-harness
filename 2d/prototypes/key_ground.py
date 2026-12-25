"""The key-colour ground that a Z-Image picture is asked for, and the cut-out made from it.

One place for the ground's wording: a style string holds GROUND where the ground is described, and `fill` puts the key's
phrase there. Green is the default, since Z-Image paints it more evenly than magenta; a green or teal subject names
magenta, and one that wears both names blue.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cliptools"))
import still_client  # noqa: E402
from still_client import CutoutError  # noqa: E402,F401

GROUND = "{ground}"
DEFAULT_KEY = "green"
_EVEN = "the background one even colour with no shadow and no gradient"
PHRASES = {
    "green": f"flat solid pure bright green chroma key background, {_EVEN}",
    "magenta": f"flat solid pure magenta background, {_EVEN}",
    "blue": f"flat solid pure bright blue chroma key background, {_EVEN}",
}
KEYS = tuple(sorted(PHRASES))


def fill(style, key=DEFAULT_KEY):
    """`style` with the key's ground phrase at GROUND, or after it when it names no place."""
    if key not in PHRASES:
        raise SystemExit(f"unknown key {key!r}; valid: {', '.join(KEYS)}")
    if GROUND in style:
        return style.replace(GROUND, PHRASES[key])
    return f"{style}, {PHRASES[key]}"


def require_keyer():
    """Stop before any GPU work when the keyer cannot run."""
    try:
        still_client.require()
    except CutoutError as e:
        raise SystemExit(str(e))


def cut(opaque, out, key, min_ring=None, strip_lean=False):
    """Cut `opaque` out to `out`. Returns the report, or None after printing the keyer's refusal; an earlier run's cut-out
    at `out` then goes, since it is not of this picture."""
    try:
        return still_client.cut(opaque, out, key, min_ring, strip_lean)
    except CutoutError as e:
        print(f"  NOT CUT OUT: {e}", file=sys.stderr)
        for old in stale(opaque, out):
            old.unlink(missing_ok=True)
        return None


def stale(opaque, out):
    """The files a refused cut leaves out of date: `out` and its report, and never the picture itself. Pure."""
    return [p for p in (Path(out), still_client.report_path(out)) if p != Path(opaque)]


def cut_sprite(saved, key, min_ring=None):
    """The `_rgba_` sprite made beside the `_opaque_` render among `saved`, or None when it is refused."""
    opaque = next((p for p in saved if "_opaque_" in p.name), None)
    if opaque is None:
        raise SystemExit(f"no opaque render among {[p.name for p in saved]}")
    out = opaque.with_name(opaque.name.replace("_opaque_", "_rgba_"))
    return out if cut(opaque, out, key, min_ring) else None


def removal_node(graph):
    """The first node of an API graph that loads or runs a background-removal model, or None."""
    for node_id, node in graph.items():
        if node.get("class_type") in ("LoadBackgroundRemovalModel", "RemoveBackground"):
            return f"{node_id} ({node['class_type']})"
    return None
