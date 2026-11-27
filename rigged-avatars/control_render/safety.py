"""Pure predicates for the runner's two destructive decisions: where it may write, and what it may delete on ai2."""
import re
from pathlib import Path

MKTEMP_DIR = re.compile(r"/tmp/tmp\.[A-Za-z0-9]{10}")


def may_write(out, sources):
    """(allowed, reason). Refuses an output folder that is, is inside, or contains the folder of a source file (the rig
    and the table), after resolving symlinks. A symlinked source protects both its own folder and its target's."""
    o = Path(out).resolve()
    for s in sources:
        for q in sorted({Path(s).absolute().parent.resolve(), Path(s).resolve().parent}):
            if o == q:
                return False, f"output {out} is the protected folder {q} (of {s})"
            if q in o.parents:
                return False, f"output {out} is inside the protected folder {q} (of {s})"
            if o in q.parents:
                return False, f"output {out} contains the protected folder {q} (of {s})"
    return True, "ok"


def may_remove_remote(path):
    """True only for a whole `mktemp -d` path: /tmp/tmp. and ten letters or digits, nothing before or after."""
    return isinstance(path, str) and MKTEMP_DIR.fullmatch(path) is not None
