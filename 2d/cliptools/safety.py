"""The decision whether the tool may write under an output folder: a pure predicate, separate from any write."""
from pathlib import Path


def may_write(out, protected):
    """(allowed, reason). Refuses an output path that is, is inside, or contains any protected folder (the input clip
    folders and the anchor's folder), after resolving symlinks. `out` is the output folder, or the file itself for a
    command that writes one named file. Reads the file system only to resolve paths."""
    o = Path(out).resolve()
    for p in protected:
        q = Path(p).resolve()
        if o == q:
            return False, f"output {out} is the protected folder {p}"
        if q in o.parents:
            return False, f"output {out} is inside the protected folder {p}"
        if o in q.parents:
            return False, f"output {out} contains the protected folder {p}"
    return True, "ok"
